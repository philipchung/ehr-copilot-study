import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { SideDrawer } from "./SideDrawer";

function DrawerHarness(props: { compactHandle?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <SideDrawer
      title="Task Dashboard Help"
      handleLabel="Help"
      compactHandle={props.compactHandle}
      open={open}
      onToggle={() => setOpen((current) => !current)}
    >
      <p>Drawer body</p>
    </SideDrawer>
  );
}

describe("SideDrawer", () => {
  it("renders a compact closed-state trigger with the expected accessible label", () => {
    const onToggle = vi.fn();
    const { container } = render(
      <SideDrawer
        title="Task Dashboard Help"
        handleLabel="Help"
        open={false}
        onToggle={onToggle}
      >
        <p>Drawer body</p>
      </SideDrawer>,
    );

    expect(
      screen.getByRole("button", {
        name: "Show Task Dashboard Help",
      }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("button", {
        name: "Close Task Dashboard Help",
      }),
    ).not.toBeInTheDocument();
    expect(container.querySelector(".admin-side-drawer")).not.toHaveClass(
      "open",
    );
  });

  it("opens through the tab trigger and closes through the internal close control", () => {
    const { container } = render(<DrawerHarness />);

    const trigger = screen.getByRole("button", {
      name: "Show Task Dashboard Help",
    });
    fireEvent.click(trigger);

    expect(
      screen.queryByRole("button", {
        name: "Show Task Dashboard Help",
      }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Close Task Dashboard Help",
      }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Task Dashboard Help")).toBeInTheDocument();
    expect(screen.getByText("Drawer body")).toBeInTheDocument();
    expect(container.querySelector(".admin-side-drawer")).toHaveClass("open");

    fireEvent.click(
      screen.getByRole("button", {
        name: "Close Task Dashboard Help",
      }),
    );

    expect(
      screen.getByRole("button", {
        name: "Show Task Dashboard Help",
      }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("button", {
        name: "Close Task Dashboard Help",
      }),
    ).not.toBeInTheDocument();
    expect(container.querySelector(".admin-side-drawer")).not.toHaveClass(
      "open",
    );
  });

  it("preserves the compact-handle sizing class for specialized consumers", () => {
    const { container } = render(<DrawerHarness compactHandle />);

    expect(container.querySelector(".admin-side-drawer")).toHaveClass(
      "compact-handle",
    );
  });

  it("can trap focus inside an open help-style drawer", async () => {
    render(
      <SideDrawer
        title="Task Dashboard Help"
        handleLabel="Help"
        open
        trapFocusWhenOpen
        onToggle={vi.fn()}
      >
        <button type="button">Open Tutorial</button>
      </SideDrawer>,
    );

    const closeButton = screen.getByRole("button", {
      name: "Close Task Dashboard Help",
    });
    const tutorialButton = screen.getByRole("button", {
      name: "Open Tutorial",
    });

    await waitFor(() => expect(closeButton).toHaveFocus());

    tutorialButton.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(closeButton).toHaveFocus();

    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(tutorialButton).toHaveFocus();
  });
});
