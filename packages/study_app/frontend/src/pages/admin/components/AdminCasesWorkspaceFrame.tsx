import {
  useEffect,
  useRef,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";

import { usePersistentLocalState } from "../../../hooks/usePersistentLocalState";

const DEFAULT_INSPECTOR_WIDTH = 380;
const MIN_INSPECTOR_WIDTH = 320;

function maxInspectorWidth() {
  if (typeof window === "undefined") {
    return 720;
  }
  return Math.min(720, Math.round(window.innerWidth * 0.5));
}

function clampInspectorWidth(width: number) {
  return Math.max(MIN_INSPECTOR_WIDTH, Math.min(maxInspectorWidth(), Math.round(width)));
}

export function AdminCasesWorkspaceFrame(props: {
  hasInspector: boolean;
  inspector: ReactNode;
  children: ReactNode;
  storageKey?: string;
}) {
  const [inspectorWidth, setInspectorWidth] = usePersistentLocalState<number>(
    props.storageKey ?? "study-app:admin-cases-inspector-width",
    () => DEFAULT_INSPECTOR_WIDTH,
  );
  const resizeCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      resizeCleanupRef.current?.();
    };
  }, []);

  const updateInspectorWidth = (nextWidth: number) => {
    setInspectorWidth(clampInspectorWidth(nextWidth));
  };

  const stopResize = () => {
    resizeCleanupRef.current?.();
    resizeCleanupRef.current = null;
    document.body.classList.remove("admin-inspector-resizing");
  };

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!props.hasInspector || window.innerWidth <= 1200) {
      return;
    }
    event.preventDefault();
    document.body.classList.add("admin-inspector-resizing");
    const startX = event.clientX;
    const startWidth = inspectorWidth;
    const handlePointerMove = (moveEvent: PointerEvent) => {
      const deltaX = startX - moveEvent.clientX;
      updateInspectorWidth(startWidth + deltaX);
    };
    const handlePointerUp = () => stopResize();
    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp, { once: true });
    window.addEventListener("pointercancel", handlePointerUp, { once: true });
    resizeCleanupRef.current = () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  };

  const nudgeInspector = (delta: number) => {
    updateInspectorWidth(inspectorWidth + delta);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      nudgeInspector(16);
    }
    if (event.key === "ArrowRight") {
      event.preventDefault();
      nudgeInspector(-16);
    }
  };

  return (
    <div
      className={`admin-cases-workspace${props.hasInspector ? " with-inspector" : ""}`}
      style={
        props.hasInspector
          ? ({
              "--admin-case-inspector-width": `${clampInspectorWidth(inspectorWidth)}px`,
            } as CSSProperties)
          : undefined
      }
    >
      <div className="admin-cases-workspace-main">{props.children}</div>
      {props.hasInspector ? (
        <>
          <div
            role="separator"
            aria-label="Resize case details panel"
            aria-orientation="vertical"
            tabIndex={0}
            className="admin-cases-workspace-resize-handle"
            onPointerDown={startResize}
            onKeyDown={handleKeyDown}
          />
          <div className="admin-cases-workspace-inspector">{props.inspector}</div>
        </>
      ) : null}
    </div>
  );
}
