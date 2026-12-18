import { describe, expect, it, vi } from "vitest";

import { startPointerResizeSession } from "./pointerResizeSession";

describe("startPointerResizeSession", () => {
  it("binds only pointer listeners and ignores other pointers", () => {
    const addEventListenerSpy = vi.spyOn(window, "addEventListener");
    const removeEventListenerSpy = vi.spyOn(window, "removeEventListener");
    const onMove = vi.fn();
    const onEnd = vi.fn();
    const target = document.createElement("button");
    const setPointerCapture = vi.fn();
    const releasePointerCapture = vi.fn();
    target.setPointerCapture = setPointerCapture;
    target.releasePointerCapture = releasePointerCapture;

    startPointerResizeSession(
      {
        clientX: 120,
        currentTarget: target,
        pointerId: 7,
        preventDefault: vi.fn(),
      } as never,
      {
        onMove,
        onEnd,
      },
    );

    expect(addEventListenerSpy.mock.calls.map(([name]) => name)).toEqual([
      "pointermove",
      "pointerup",
      "pointercancel",
    ]);
    expect(setPointerCapture).toHaveBeenCalledWith(7);

    const pointerMoveHandler = addEventListenerSpy.mock.calls.find(
      ([name]) => name === "pointermove",
    )?.[1] as (event: PointerEvent) => void;
    const pointerUpHandler = addEventListenerSpy.mock.calls.find(
      ([name]) => name === "pointerup",
    )?.[1] as (event: PointerEvent) => void;

    pointerMoveHandler({ pointerId: 8 } as PointerEvent);
    pointerMoveHandler({ pointerId: 7, clientX: 160 } as PointerEvent);
    pointerUpHandler({ pointerId: 7 } as PointerEvent);

    expect(onMove).toHaveBeenCalledTimes(1);
    expect(onEnd).toHaveBeenCalledTimes(1);
    expect(releasePointerCapture).toHaveBeenCalledWith(7);
    expect(removeEventListenerSpy.mock.calls.map(([name]) => name)).toEqual([
      "pointermove",
      "pointerup",
      "pointercancel",
    ]);
  });
});
