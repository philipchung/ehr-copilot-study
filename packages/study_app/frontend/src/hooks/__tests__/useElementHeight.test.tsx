import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useElementHeight } from "../useElementHeight";

describe("useElementHeight", () => {
  const originalResizeObserver = globalThis.ResizeObserver;
  const observe = vi.fn();
  const disconnect = vi.fn();
  class MockResizeObserver {
    observe = observe;
    disconnect = disconnect;
  }

  beforeEach(() => {
    observe.mockClear();
    disconnect.mockClear();
    globalThis.ResizeObserver = MockResizeObserver as unknown as typeof ResizeObserver;
  });

  afterEach(() => {
    globalThis.ResizeObserver = originalResizeObserver;
  });

  it("measures the element once and keeps the observer stable across rerenders", () => {
    const element = document.createElement("div");
    vi.spyOn(element, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      width: 100,
      height: 48,
      top: 0,
      right: 100,
      bottom: 48,
      left: 0,
      toJSON: () => ({}),
    });

    const { result, rerender, unmount } = renderHook(() => useElementHeight<HTMLDivElement>());

    act(() => {
      result.current.ref(element);
    });

    expect(result.current.height).toBe(48);
    expect(observe).toHaveBeenCalledWith(element);

    rerender();

    expect(observe).toHaveBeenCalledTimes(1);

    unmount();

    expect(disconnect).toHaveBeenCalledTimes(1);
  });
});
