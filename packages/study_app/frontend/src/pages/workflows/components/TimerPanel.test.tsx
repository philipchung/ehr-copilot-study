import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useTaskTimer } from "../../../hooks/useTaskTimer";
import { TimerPanel } from "./TimerPanel";

function buildTimer(overrides: Partial<ReturnType<typeof useTaskTimer>> = {}) {
  return {
    finalize: vi.fn(async () => undefined),
    isRunning: false,
    isSuspended: false,
    markQuestionnaireStarted: vi.fn(async () => undefined),
    pause: vi.fn(async () => undefined),
    rawElapsedSeconds: 10,
    resume: vi.fn(async () => undefined),
    start: vi.fn(async () => undefined),
    systemActiveSeconds: 5,
    touch: vi.fn(),
    ...overrides,
  } as ReturnType<typeof useTaskTimer>;
}

describe("TimerPanel", () => {
  it("pauses the active timer through the visible control", () => {
    const timer = buildTimer({ isRunning: true });

    render(<TimerPanel timer={timer} offline={false} />);

    fireEvent.click(screen.getByRole("button", { name: "Pause active timer" }));

    expect(timer.pause).toHaveBeenCalledWith({ reason: "manual_pause" });
  });

  it("resumes the timer through the visible control", () => {
    const timer = buildTimer({ isRunning: false });

    render(<TimerPanel timer={timer} offline={false} />);

    fireEvent.click(screen.getByRole("button", { name: "Resume active timer" }));

    expect(timer.resume).toHaveBeenCalledTimes(1);
  });

  it("keeps the manual timer control available while offline", () => {
    const timer = buildTimer({ isRunning: true });

    render(<TimerPanel timer={timer} offline={true} />);

    const button = screen.getByRole("button", { name: "Pause active timer" });
    expect(button).toBeEnabled();

    fireEvent.click(button);

    expect(timer.pause).toHaveBeenCalledWith({ reason: "manual_pause" });
  });

  it("hides the control when timer interactions are disabled", () => {
    const timer = buildTimer({ isRunning: true });

    render(<TimerPanel timer={timer} offline={false} interactive={false} />);

    expect(screen.queryByRole("button", { name: /active timer/i })).toBeNull();
  });
});
