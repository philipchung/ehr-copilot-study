import { useState } from "react";

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Modal } from "./Modal";

function ModalHarness(props: { blocking?: boolean; onClose?: () => void }) {
  const [open, setOpen] = useState(false);

  return (
    <div>
      <button type="button" data-testid="modal-opener" onClick={() => setOpen(true)}>
        Open
      </button>
      {open ? (
        <Modal
          title="Example dialog"
          onClose={() => {
            props.onClose?.();
            setOpen(false);
          }}
          blocking={props.blocking}
        >
          <button type="button" data-testid="modal-first-action">
            First action
          </button>
          <button type="button" data-testid="modal-second-action">
            Second action
          </button>
        </Modal>
      ) : null}
      <button type="button" data-testid="modal-outside-action">
        Outside
      </button>
    </div>
  );
}

function ModalTextareaHarness(props: { initialFocusSelector?: string } = {}) {
  const [open, setOpen] = useState(true);
  const [value, setValue] = useState("");

  return open ? (
    <Modal
      title="ChatEHR Raw Data"
      onClose={() => setOpen(false)}
      actionLabel="Auto-parse ChatEHR"
      onAction={() => undefined}
      initialFocusSelector={props.initialFocusSelector}
    >
      <textarea
        data-modal-initial-focus="chat-ehr-raw-text"
        data-testid="modal-textarea"
        value={value}
        onChange={(event) => setValue(event.target.value)}
      />
    </Modal>
  ) : null;
}

function NestedModalHarness(props: { onChildClose?: () => void; onParentClose?: () => void }) {
  const [parentOpen, setParentOpen] = useState(true);
  const [childOpen, setChildOpen] = useState(false);

  return parentOpen ? (
    <Modal
      title="Parent dialog"
      onClose={() => {
        props.onParentClose?.();
        setParentOpen(false);
      }}
    >
      <button type="button" onClick={() => setChildOpen(true)}>
        Open child
      </button>
      {childOpen ? (
        <Modal
          title="Child dialog"
          onClose={() => {
            props.onChildClose?.();
            setChildOpen(false);
          }}
        >
          <button type="button">Child action</button>
        </Modal>
      ) : null}
    </Modal>
  ) : null;
}

describe("Modal", () => {
  it("moves focus into the dialog when it opens", () => {
    render(<ModalHarness />);

    const opener = screen.getByTestId("modal-opener");
    opener.focus();
    expect(opener).toHaveFocus();

    fireEvent.click(opener);

    expect(screen.getByTestId("modal-first-action")).toHaveFocus();
  });

  it("uses the configured initial focus target when provided", () => {
    render(
      <ModalTextareaHarness initialFocusSelector='[data-modal-initial-focus="chat-ehr-raw-text"]' />,
    );

    expect(screen.getByTestId("modal-textarea")).toHaveFocus();
  });

  it("falls back to the first focusable element when configured initial focus is unavailable", () => {
    render(<ModalTextareaHarness initialFocusSelector="[data-missing-focus-target]" />);

    expect(screen.getByRole("button", { name: "Auto-parse ChatEHR" })).toHaveFocus();
  });

  it("renders the dialog into the document body portal instead of inline", () => {
    const { container } = render(<ModalHarness />);

    fireEvent.click(screen.getByTestId("modal-opener"));

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(container).not.toContainElement(dialog);
    expect(document.body).toContainElement(dialog);
  });

  it("traps keyboard focus within the dialog", () => {
    render(<ModalHarness />);

    fireEvent.click(screen.getByTestId("modal-opener"));

    const firstAction = screen.getByTestId("modal-first-action");
    const secondAction = screen.getByTestId("modal-second-action");
    const outsideAction = screen.getByTestId("modal-outside-action");

    secondAction.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(firstAction).toHaveFocus();

    firstAction.focus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(secondAction).toHaveFocus();

    outsideAction.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(firstAction).toHaveFocus();
  });

  it("moves focus between modal buttons with left and right arrows", () => {
    render(<ModalHarness />);

    fireEvent.click(screen.getByTestId("modal-opener"));

    const firstAction = screen.getByTestId("modal-first-action");
    const secondAction = screen.getByTestId("modal-second-action");

    firstAction.focus();
    fireEvent.keyDown(document, { key: "ArrowRight" });
    expect(secondAction).toHaveFocus();

    fireEvent.keyDown(document, { key: "ArrowRight" });
    expect(firstAction).toHaveFocus();

    fireEvent.keyDown(document, { key: "ArrowLeft" });
    expect(secondAction).toHaveFocus();
  });

  it("leaves arrow keys alone when focus is not on a modal button", () => {
    render(<ModalTextareaHarness />);

    const textarea = screen.getByTestId("modal-textarea");
    textarea.focus();

    fireEvent.keyDown(document, { key: "ArrowRight" });

    expect(textarea).toHaveFocus();
  });

  it("closes on Escape and restores focus to the opener", () => {
    const onClose = vi.fn();
    render(<ModalHarness onClose={onClose} />);

    const opener = screen.getByTestId("modal-opener");
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByTestId("modal-first-action")).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("only lets the topmost nested modal handle Escape", () => {
    const onChildClose = vi.fn();
    const onParentClose = vi.fn();
    render(
      <NestedModalHarness onChildClose={onChildClose} onParentClose={onParentClose} />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Open child" }));
    expect(screen.getByRole("dialog", { name: "Parent dialog" })).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Child dialog" })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });

    expect(onChildClose).toHaveBeenCalledTimes(1);
    expect(onParentClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Parent dialog" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Child dialog" })).not.toBeInTheDocument();
  });

  it("does not passively close blocking dialogs from Escape or overlay clicks", () => {
    const onClose = vi.fn();
    render(<ModalHarness blocking onClose={onClose} />);

    fireEvent.click(screen.getByTestId("modal-opener"));
    const dialog = screen.getByRole("dialog");
    const overlay = document.querySelector(".modal-overlay");
    expect(overlay).not.toBeNull();

    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(overlay!);

    expect(onClose).not.toHaveBeenCalled();
    expect(dialog).toBeInTheDocument();
  });

  it("keeps textarea focus during modal re-renders", () => {
    render(<ModalTextareaHarness />);

    const textarea = screen.getByTestId("modal-textarea");
    textarea.focus();
    expect(textarea).toHaveFocus();

    fireEvent.change(textarea, { target: { value: "Updated ChatEHR text" } });

    expect(textarea).toHaveFocus();
    expect(textarea).toHaveValue("Updated ChatEHR text");
  });

  it("marks the document body while a modal is open and clears it on close", () => {
    render(<ModalHarness />);

    expect(document.body).not.toHaveClass("modal-open");

    fireEvent.click(screen.getByTestId("modal-opener"));
    expect(document.body).toHaveClass("modal-open");
    expect(document.body.dataset.modalOpenCount).toBe("1");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.body).not.toHaveClass("modal-open");
    expect(document.body.dataset.modalOpenCount).toBeUndefined();
  });
});
