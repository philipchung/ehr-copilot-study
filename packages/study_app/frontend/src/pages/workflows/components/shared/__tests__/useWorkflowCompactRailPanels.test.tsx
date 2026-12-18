import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useWorkflowCompactRailPanels } from "../useWorkflowCompactRailPanels";

describe("useWorkflowCompactRailPanels", () => {
  it("does not republish unchanged panels while compact", () => {
    const setCompactRailPanels = vi.fn();
    const caseInfoPanel = <div>Case info</div>;
    const timerPanel = <div>Timer</div>;
    const { rerender, unmount } = renderHook(
      ({ mode }) =>
        useWorkflowCompactRailPanels({
          caseInfoPanel,
          mode,
          setCompactRailPanels,
          timerPanel,
        }),
      {
        initialProps: {
          mode: "compact" as "compact" | "full",
        },
      },
    );

    expect(setCompactRailPanels).toHaveBeenCalledTimes(1);
    expect(setCompactRailPanels).toHaveBeenLastCalledWith({
      caseInfo: caseInfoPanel,
      timer: timerPanel,
    });

    rerender({ mode: "compact" as "compact" | "full" });
    expect(setCompactRailPanels).toHaveBeenCalledTimes(1);

    unmount();
    expect(setCompactRailPanels).toHaveBeenCalledTimes(2);
    expect(setCompactRailPanels).toHaveBeenLastCalledWith({});
  });

  it("does not republish when semantic keys are unchanged", () => {
    const setCompactRailPanels = vi.fn();
    const { rerender } = renderHook(
      ({ caseInfoPanel, timerPanel }) =>
        useWorkflowCompactRailPanels({
          caseInfoPanel,
          caseInfoPanelKey: "case-1",
          mode: "compact",
          setCompactRailPanels,
          timerPanel,
          timerPanelKey: "timer-1",
        }),
      {
        initialProps: {
          caseInfoPanel: <div>Case info 1</div>,
          timerPanel: <div>Timer 1</div>,
        },
      },
    );

    expect(setCompactRailPanels).toHaveBeenCalledTimes(1);

    rerender({
      caseInfoPanel: <div>Case info 2</div>,
      timerPanel: <div>Timer 2</div>,
    });

    expect(setCompactRailPanels).toHaveBeenCalledTimes(1);
  });

  it("clears panels when the shell leaves compact mode", () => {
    const setCompactRailPanels = vi.fn();
    const caseInfoPanel = <div>Case info</div>;
    const timerPanel = <div>Timer</div>;
    const { rerender } = renderHook(
      ({ mode }) =>
        useWorkflowCompactRailPanels({
          caseInfoPanel,
          mode,
          setCompactRailPanels,
          timerPanel,
        }),
      {
        initialProps: {
          mode: "compact" as "compact" | "full",
        },
      },
    );

    rerender({ mode: "full" as "compact" | "full" });
    expect(setCompactRailPanels).toHaveBeenCalledTimes(2);
    expect(setCompactRailPanels).toHaveBeenLastCalledWith({});

    rerender({ mode: "full" as "compact" | "full" });
    expect(setCompactRailPanels).toHaveBeenCalledTimes(2);
  });
});
