import type { PointerEvent as ReactPointerEvent } from "react";

type PointerResizeStartEvent<TElement extends Element = Element> = Pick<
  ReactPointerEvent<TElement>,
  "clientX" | "currentTarget" | "pointerId" | "preventDefault"
>;

export function startPointerResizeSession<TElement extends Element>(
  event: PointerResizeStartEvent<TElement>,
  handlers: {
    onMove: (moveEvent: PointerEvent) => void;
    onEnd?: () => void;
  },
) {
  event.preventDefault();
  const target = event.currentTarget;

  if ("setPointerCapture" in target) {
    try {
      target.setPointerCapture(event.pointerId);
    } catch {
      // Ignore browsers that reject capture for synthetic events in tests.
    }
  }

  const cleanup = () => {
    window.removeEventListener("pointermove", handlePointerMove);
    window.removeEventListener("pointerup", handlePointerEnd);
    window.removeEventListener("pointercancel", handlePointerEnd);
    if ("releasePointerCapture" in target) {
      try {
        target.releasePointerCapture(event.pointerId);
      } catch {
        // Ignore browsers that reject capture release after the session has ended.
      }
    }
  };

  const handlePointerMove = (moveEvent: PointerEvent) => {
    if (moveEvent.pointerId !== event.pointerId) {
      return;
    }
    handlers.onMove(moveEvent);
  };

  const handlePointerEnd = (moveEvent: PointerEvent) => {
    if (moveEvent.pointerId !== event.pointerId) {
      return;
    }
    cleanup();
    handlers.onEnd?.();
  };

  window.addEventListener("pointermove", handlePointerMove);
  window.addEventListener("pointerup", handlePointerEnd);
  window.addEventListener("pointercancel", handlePointerEnd);

  return cleanup;
}
