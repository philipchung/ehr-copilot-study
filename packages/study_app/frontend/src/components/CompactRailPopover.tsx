import {
  type CSSProperties,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

type CompactRailPopoverProps = {
  label: string;
  icon: ReactNode;
  isOpen: boolean;
  isPinned: boolean;
  openPreview: () => void;
  pin: () => void;
  close: () => void;
  children: ReactNode;
  testId?: string;
  disabled?: boolean;
  placement?: "side" | "bottom-center";
  popoverClassName?: string;
  triggerClassName?: string;
};

export function CompactRailPopover(props: CompactRailPopoverProps) {
  const { close, isOpen, isPinned } = props;
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const closeTimeoutRef = useRef<number | null>(null);
  const [popoverStyle, setPopoverStyle] = useState<CSSProperties>({ left: 0, top: 0 });

  const clearCloseTimeout = useCallback(() => {
    if (closeTimeoutRef.current !== null) {
      window.clearTimeout(closeTimeoutRef.current);
      closeTimeoutRef.current = null;
    }
  }, []);

  const closePopover = useCallback(() => {
    clearCloseTimeout();
    close();
  }, [clearCloseTimeout, close]);

  const scheduleClose = useCallback(() => {
    clearCloseTimeout();
    if (isPinned) {
      return;
    }
    closeTimeoutRef.current = window.setTimeout(() => {
      const activeElement = document.activeElement;
      if (
        triggerRef.current?.contains(activeElement) ||
        popoverRef.current?.contains(activeElement)
      ) {
        return;
      }
      closePopover();
    }, 110);
  }, [clearCloseTimeout, closePopover, isPinned]);

  useEffect(() => {
    return () => clearCloseTimeout();
  }, [clearCloseTimeout]);

  useEffect(() => {
    if (!isOpen) {
      clearCloseTimeout();
      return;
    }
    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        popoverRef.current?.contains(target)
      ) {
        return;
      }
      closePopover();
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        closePopover();
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [clearCloseTimeout, closePopover, isOpen]);

  useLayoutEffect(() => {
    if (!isOpen) {
      return;
    }

    const updatePosition = () => {
      const trigger = triggerRef.current;
      const popover = popoverRef.current;
      if (!trigger || !popover) {
        return;
      }
      const triggerRect = trigger.getBoundingClientRect();
      const popoverRect = popover.getBoundingClientRect();
      const viewportPadding = 12;
      const gutter = 10;
      const left =
        props.placement === "bottom-center"
          ? Math.max(
              viewportPadding,
              Math.min(
                triggerRect.left + triggerRect.width / 2 - popoverRect.width / 2,
                window.innerWidth - popoverRect.width - viewportPadding,
              ),
            )
          : Math.max(
              viewportPadding,
              Math.min(
                triggerRect.right + gutter,
                window.innerWidth - popoverRect.width - viewportPadding,
              ),
            );
      const top =
        props.placement === "bottom-center"
          ? Math.max(
              viewportPadding,
              Math.min(
                triggerRect.bottom + gutter,
                window.innerHeight - popoverRect.height - viewportPadding,
              ),
            )
          : Math.max(
              viewportPadding,
              Math.min(
                triggerRect.top + triggerRect.height / 2 - popoverRect.height / 2,
                window.innerHeight - popoverRect.height - viewportPadding,
              ),
            );
      setPopoverStyle({
        left,
        top,
        maxHeight: Math.max(140, window.innerHeight - viewportPadding * 2),
      });
    };

    const frame = window.requestAnimationFrame(updatePosition);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [isOpen, props.placement]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`icon-button compact-rail-icon-button${props.isOpen ? " is-open" : ""}${
          props.triggerClassName ? ` ${props.triggerClassName}` : ""
        }`}
        aria-expanded={props.isOpen}
        aria-haspopup="dialog"
        aria-label={props.label}
        data-testid={props.testId}
        disabled={props.disabled}
        onMouseEnter={() => {
          clearCloseTimeout();
          props.openPreview();
        }}
        onMouseLeave={scheduleClose}
        onFocus={() => {
          clearCloseTimeout();
          props.openPreview();
        }}
        onBlur={scheduleClose}
        onClick={() => {
          clearCloseTimeout();
          props.pin();
        }}
      >
        <span className="compact-rail-icon" aria-hidden="true">
          {props.icon}
        </span>
      </button>
      {isOpen && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={popoverRef}
              className={`compact-rail-popover${props.isPinned ? " is-pinned" : ""}${
                props.popoverClassName ? ` ${props.popoverClassName}` : ""
              }`}
              role="dialog"
              aria-label={props.label}
              style={popoverStyle}
              onMouseEnter={clearCloseTimeout}
              onMouseLeave={scheduleClose}
              onFocus={clearCloseTimeout}
              onBlur={scheduleClose}
            >
              {props.children}
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
