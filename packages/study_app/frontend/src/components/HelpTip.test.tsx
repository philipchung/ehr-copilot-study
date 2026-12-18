import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HelpTip } from "./HelpTip";

describe("HelpTip", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  it("keeps the tooltip trigger out of the tab order", () => {
    render(<HelpTip text="Helpful details" label="Field help" />);

    expect(screen.getByRole("button", { name: "Field help" })).toHaveAttribute("tabindex", "-1");
  });

  it("shows a hover preview and closes it when the pointer leaves", () => {
    render(<HelpTip text="Helpful details" label="Field help" />);

    const trigger = screen.getByRole("button", { name: "Field help" });
    fireEvent.mouseEnter(trigger);
    expect(screen.getByRole("dialog", { name: "Field help" })).toBeInTheDocument();

    fireEvent.mouseLeave(trigger);
    act(() => {
      vi.advanceTimersByTime(150);
    });

    expect(screen.queryByRole("dialog", { name: "Field help" })).not.toBeInTheDocument();
  });

  it("keeps the preview open while moving from the icon into the popover", () => {
    render(<HelpTip text="Helpful details" label="Field help" />);

    const trigger = screen.getByRole("button", { name: "Field help" });
    fireEvent.mouseEnter(trigger);
    const dialog = screen.getByRole("dialog", { name: "Field help" });

    fireEvent.mouseLeave(trigger);
    fireEvent.mouseEnter(dialog);
    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByRole("dialog", { name: "Field help" })).toBeInTheDocument();

    fireEvent.mouseLeave(dialog);
    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.queryByRole("dialog", { name: "Field help" })).not.toBeInTheDocument();
  });

  it("pins the popover on click and closes it on outside click", () => {
    render(<HelpTip text="Helpful details" label="Field help" />);

    const trigger = screen.getByRole("button", { name: "Field help" });
    fireEvent.click(trigger);
    expect(screen.getByRole("dialog", { name: "Field help" })).toBeInTheDocument();

    fireEvent.mouseLeave(trigger);
    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByRole("dialog", { name: "Field help" })).toBeInTheDocument();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog", { name: "Field help" })).not.toBeInTheDocument();
  });

  it("renders structured content while preserving the text fallback", () => {
    render(<HelpTip text="Plain help" content={<table><tbody><tr><td>Structured help</td></tr></tbody></table>} label="Field help" wide />);

    fireEvent.click(screen.getByRole("button", { name: "Field help" }));
    const dialog = screen.getByRole("dialog", { name: "Field help" });
    expect(dialog).toHaveClass("help-tip-bubble--wide");
    expect(screen.getByRole("table")).toHaveTextContent("Structured help");
    expect(dialog).not.toHaveTextContent("Plain help");
  });
});
