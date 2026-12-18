import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TOAST_EXIT_DURATION_MS, ToastProvider, useToast } from "./ToastProvider";

function ToastHarness() {
  const toast = useToast();

  return (
    <div>
      <button type="button" onClick={() => toast.success("Saved toast")}>
        Success
      </button>
      <button type="button" onClick={() => toast.info("Info toast")}>
        Info
      </button>
      <button type="button" onClick={() => toast.error("Error toast")}>
        Error
      </button>
      <button type="button" onClick={() => toast.info("First toast")}>
        First
      </button>
      <button type="button" onClick={() => toast.success("Second toast")}>
        Second
      </button>
    </div>
  );
}

describe("ToastProvider", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  it("stacks the newest toast first", () => {
    const { container } = render(
      <ToastProvider>
        <ToastHarness />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "First" }));
    fireEvent.click(screen.getByRole("button", { name: "Second" }));

    expect(
      Array.from(container.querySelectorAll(".app-toast")).map((node) => node.textContent),
    ).toEqual(["Second toast", "First toast"]);
  });

  it("dismisses success and info toasts after 3600ms", () => {
    render(
      <ToastProvider>
        <ToastHarness />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Success" }));
    fireEvent.click(screen.getByRole("button", { name: "Info" }));

    expect(screen.getAllByRole("status")).toHaveLength(2);

    act(() => {
      vi.advanceTimersByTime(3599);
    });

    expect(screen.getAllByRole("status")).toHaveLength(2);

    act(() => {
      vi.advanceTimersByTime(1);
    });

    expect(screen.getAllByRole("status")).toHaveLength(2);
    expect(screen.getAllByRole("status").every((toast) => toast.classList.contains("is-exiting"))).toBe(
      true,
    );

    act(() => {
      vi.advanceTimersByTime(TOAST_EXIT_DURATION_MS);
    });

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("dismisses error toasts after 6000ms and uses assertive live regions", () => {
    render(
      <ToastProvider>
        <ToastHarness />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Error" }));

    const alert = screen.getByRole("alert");
    expect(alert).toHaveAttribute("aria-live", "assertive");

    act(() => {
      vi.advanceTimersByTime(5999);
    });

    expect(screen.getByRole("alert")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(1);
    });

    expect(screen.getByRole("alert")).toHaveClass("is-exiting");

    act(() => {
      vi.advanceTimersByTime(TOAST_EXIT_DURATION_MS);
    });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("uses polite live regions for success toasts", () => {
    render(
      <ToastProvider>
        <ToastHarness />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Success" }));

    expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
  });
});
