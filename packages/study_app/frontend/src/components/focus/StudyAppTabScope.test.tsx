import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { type ReactNode, useRef } from "react";
import { describe, expect, it } from "vitest";

import {
  StudyAppTabScopeProvider,
  useOptionalStudyAppTabInitialFocus,
  useOptionalStudyAppTabStop,
} from "./StudyAppTabScope";

function TestScope({ children }: { children: ReactNode }) {
  return (
    <StudyAppTabScopeProvider scopeId="test-scope">
      {children}
    </StudyAppTabScopeProvider>
  );
}

function RegisteredButton(props: { label: string }) {
  const ref = useRef<HTMLButtonElement | null>(null);
  useOptionalStudyAppTabStop({
    elementRef: ref,
    id: props.label,
  });
  return (
    <button type="button" ref={ref}>
      {props.label}
    </button>
  );
}

function InitialFocusInput(props: { label: string }) {
  const ref = useRef<HTMLInputElement | null>(null);
  useOptionalStudyAppTabInitialFocus({
    focus: () => {
      ref.current?.focus();
      return document.activeElement === ref.current;
    },
  });
  return <input aria-label={props.label} ref={ref} />;
}

describe("StudyAppTabScopeProvider", () => {
  it("cycles forward and backward through page-region stops plus registered stops", async () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">First</button>
          <input aria-label="Second" />
        </section>
        <RegisteredButton label="Help" />
      </TestScope>,
    );

    screen.getByRole("button", { name: "First" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() => expect(screen.getByLabelText("Second")).toHaveFocus());

    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Help" })).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "First" })).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Help" })).toHaveFocus(),
    );
  });

  it("moves between focused page-region buttons with arrow keys", async () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">Back to Task Dashboard</button>
          <button type="button">View ChatEHR Raw Data</button>
          <button type="button">Help</button>
        </section>
      </TestScope>,
    );

    screen.getByRole("button", { name: "Back to Task Dashboard" }).focus();
    fireEvent.keyDown(document, { key: "ArrowRight" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "View ChatEHR Raw Data" }),
      ).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "ArrowDown" });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Help" })).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "ArrowLeft" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "View ChatEHR Raw Data" }),
      ).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "ArrowUp" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Back to Task Dashboard" }),
      ).toHaveFocus(),
    );
  });

  it("preserves native arrow keys inside editable controls", () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">Back to Task Dashboard</button>
          <input aria-label="Editable field" />
          <button type="button">View ChatEHR Raw Data</button>
        </section>
      </TestScope>,
    );

    const input = screen.getByLabelText("Editable field");
    input.focus();
    fireEvent.keyDown(document, { key: "ArrowRight" });

    expect(input).toHaveFocus();
  });

  it("uses an initial focus target only when tabbing into the scope", async () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">Header Action</button>
          <InitialFocusInput label="Content Field" />
        </section>
        <RegisteredButton label="Help" />
      </TestScope>,
    );

    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByLabelText("Content Field")).toHaveFocus(),
    );

    screen.getByRole("button", { name: "Help" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Header Action" }),
      ).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByLabelText("Content Field")).toHaveFocus(),
    );
  });

  it("skips hidden, disabled, and non-tabbable radio controls", async () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">First</button>
          <button type="button" disabled>
            Disabled
          </button>
          <button type="button" hidden>
            Hidden
          </button>
          <label>
            <input type="radio" name="choice" value="one" />
            One
          </label>
          <label>
            <input type="radio" name="choice" value="two" defaultChecked />
            Two
          </label>
          <button type="button">Last</button>
        </section>
      </TestScope>,
    );

    screen.getByRole("button", { name: "First" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: "Two" })).toHaveFocus(),
    );

    fireEvent.keyDown(document, { key: "Tab" });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Last" })).toHaveFocus(),
    );
  });

  it("does not take over Tab while a modal dialog is open", () => {
    render(
      <TestScope>
        <section data-study-app-tab-region="page">
          <button type="button">First</button>
          <button type="button">Second</button>
        </section>
        <div role="dialog" aria-modal="true" aria-label="Modal">
          <button type="button">Modal Action</button>
        </div>
      </TestScope>,
    );

    const first = screen.getByRole("button", { name: "First" });
    first.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(first).toHaveFocus();
  });
});
