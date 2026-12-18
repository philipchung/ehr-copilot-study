import { ReactNode, useEffect, useState } from "react";

import { usePersistentLocalState } from "../../hooks/usePersistentLocalState";

function clampHeight(height: number, minHeight: number) {
  if (!Number.isFinite(height)) {
    return minHeight;
  }
  return Math.max(minHeight, Math.round(height));
}

export function ResizableDashboardPanel(props: {
  storageKey: string;
  defaultHeight: number;
  minHeight?: number;
  className?: string;
  children: ReactNode;
}) {
  const minHeight = props.minHeight ?? 280;
  const [height, setHeight] = usePersistentLocalState<number>(props.storageKey, () =>
    clampHeight(props.defaultHeight, minHeight),
  );
  const [dragState, setDragState] = useState<{ startY: number; startHeight: number } | null>(null);

  useEffect(() => {
    if (!dragState) {
      return;
    }
    const currentDrag = dragState;

    function handlePointerMove(event: PointerEvent) {
      const nextHeight = currentDrag.startHeight + (event.clientY - currentDrag.startY);
      setHeight(clampHeight(nextHeight, minHeight));
    }

    function handlePointerUp() {
      setDragState(null);
    }

    document.body.classList.add("dashboard-panel-resizing");
    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerUp);
    return () => {
      document.body.classList.remove("dashboard-panel-resizing");
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  }, [dragState, minHeight, setHeight]);

  return (
    <div
      className={["dashboard-resizable-panel", props.className].filter(Boolean).join(" ")}
      style={{ height: `${clampHeight(height, minHeight)}px` }}
    >
      <div className="dashboard-resizable-panel-body">{props.children}</div>
      <button
        type="button"
        className="dashboard-panel-resize-handle"
        aria-label="Resize panel height"
        onPointerDown={(event) => {
          event.preventDefault();
          setDragState({ startY: event.clientY, startHeight: height });
        }}
      />
    </div>
  );
}
