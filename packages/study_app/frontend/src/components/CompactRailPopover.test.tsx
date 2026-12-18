import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CompactRailPopover } from "./CompactRailPopover";

function Harness() {
  const [state, setState] = useState<{ id: "first" | "second" | null; pinned: boolean }>({
    id: null,
    pinned: false,
  });

  return (
    <div>
      <CompactRailPopover
        label="First panel"
        icon={<span>1</span>}
        testId="popover-first"
        isOpen={state.id === "first"}
        isPinned={state.id === "first" && state.pinned}
        openPreview={() => setState({ id: "first", pinned: false })}
        pin={() =>
          setState((current) =>
            current.id === "first" && current.pinned
              ? { id: null, pinned: false }
              : { id: "first", pinned: true },
          )
        }
        close={() =>
          setState((current) => (current.id === "first" ? { id: null, pinned: false } : current))
        }
      >
        <div>First content</div>
      </CompactRailPopover>
      <CompactRailPopover
        label="Second panel"
        icon={<span>2</span>}
        testId="popover-second"
        isOpen={state.id === "second"}
        isPinned={state.id === "second" && state.pinned}
        openPreview={() => setState({ id: "second", pinned: false })}
        pin={() =>
          setState((current) =>
            current.id === "second" && current.pinned
              ? { id: null, pinned: false }
              : { id: "second", pinned: true },
          )
        }
        close={() =>
          setState((current) => (current.id === "second" ? { id: null, pinned: false } : current))
        }
      >
        <div>Second content</div>
      </CompactRailPopover>
    </div>
  );
}

describe("CompactRailPopover", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  it("shows a hover preview and closes it when unpinned", () => {
    render(<Harness />);

    const button = screen.getByTestId("popover-first");
    fireEvent.mouseEnter(button);
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.mouseLeave(button);
    act(() => {
      vi.advanceTimersByTime(150);
    });

    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
  });

  it("pins the popover on click and closes on outside click", () => {
    render(<Harness />);

    const button = screen.getByTestId("popover-first");
    fireEvent.click(button);
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.mouseLeave(button);
    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
  });

  it("toggles a pinned popover closed when clicked again", () => {
    render(<Harness />);

    const button = screen.getByTestId("popover-first");
    fireEvent.click(button);
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.click(button);
    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
  });

  it("closes the pinned popover on Escape", () => {
    render(<Harness />);

    fireEvent.click(screen.getByTestId("popover-first"));
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
  });

  it("opens on keyboard focus and closes when focus leaves while unpinned", () => {
    render(<Harness />);

    const button = screen.getByTestId("popover-first");
    fireEvent.focus(button);
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.blur(button);
    act(() => {
      vi.advanceTimersByTime(150);
    });

    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
  });

  it("allows only one popover to remain open at a time", () => {
    render(<Harness />);

    fireEvent.click(screen.getByTestId("popover-first"));
    expect(screen.getByRole("dialog", { name: "First panel" })).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("popover-second"));

    expect(screen.queryByRole("dialog", { name: "First panel" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Second panel" })).toBeInTheDocument();
  });
});
