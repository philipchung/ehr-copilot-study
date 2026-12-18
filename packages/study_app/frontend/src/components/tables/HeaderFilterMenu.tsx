import {
  type CSSProperties,
  type ReactNode,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

import { ChevronDownIcon } from "../Icons";

export function HeaderFilterMenu(props: {
  label: string;
  active?: boolean;
  triggerLabel?: string;
  triggerContent?: ReactNode;
  triggerAriaLabel?: string;
  triggerTitle?: string;
  triggerClassName?: string;
  align?: "start" | "end";
  hideChevron?: boolean;
  onOpenChange?: (open: boolean) => void;
  children: ReactNode;
}) {
  const popoverId = useId();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [popoverStyle, setPopoverStyle] = useState<CSSProperties>({
    top: 0,
    left: 0,
    minWidth: 220,
  });

  useEffect(() => {
    if (!open) {
      return;
    }
    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        !rootRef.current?.contains(target) &&
        !popoverRef.current?.contains(target)
      ) {
        setOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open]);

  useEffect(() => {
    props.onOpenChange?.(open);
  }, [open, props.onOpenChange]);

  useLayoutEffect(() => {
    if (!open) {
      return;
    }

    const updatePosition = () => {
      const trigger = rootRef.current;
      const popover = popoverRef.current;
      if (!trigger || !popover) {
        return;
      }

      const triggerRect = trigger.getBoundingClientRect();
      const popoverRect = popover.getBoundingClientRect();
      const viewportPadding = 12;
      const gutter = 8;
      const minWidth = Math.max(220, Math.round(triggerRect.width));
      const width = Math.min(
        Math.max(minWidth, Math.round(popoverRect.width)),
        window.innerWidth - viewportPadding * 2,
      );

      let left =
        props.align === "start" ? triggerRect.left : triggerRect.right - width;
      left = Math.max(viewportPadding, Math.min(left, window.innerWidth - width - viewportPadding));

      const belowTop = triggerRect.bottom + gutter;
      const aboveTop = triggerRect.top - popoverRect.height - gutter;
      const fitsBelow = belowTop + popoverRect.height <= window.innerHeight - viewportPadding;
      const fitsAbove = aboveTop >= viewportPadding;

      let top = belowTop;
      let maxHeight = window.innerHeight - belowTop - viewportPadding;
      let originY = "top";

      if (!fitsBelow && fitsAbove) {
        top = Math.max(viewportPadding, aboveTop);
        maxHeight = triggerRect.top - viewportPadding - gutter;
        originY = "bottom";
      } else if (!fitsBelow) {
        top = Math.max(
          viewportPadding,
          Math.min(belowTop, window.innerHeight - popoverRect.height - viewportPadding),
        );
        maxHeight = window.innerHeight - top - viewportPadding;
      }

      setPopoverStyle({
        top,
        left,
        minWidth,
        maxHeight: Math.max(120, maxHeight),
        transformOrigin: `${props.align === "start" ? "left" : "right"} ${originY}`,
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
  }, [open, props.align]);

  return (
    <div
      ref={rootRef}
      className={`table-filter-menu${props.active ? " is-active" : ""}${open ? " is-open" : ""}`}
    >
      <button
        type="button"
        className={["table-filter-trigger", props.triggerClassName ?? ""].filter(Boolean).join(" ")}
        aria-expanded={open}
        aria-controls={popoverId}
        aria-label={props.triggerAriaLabel}
        title={props.triggerTitle}
        onClick={() => setOpen((current) => !current)}
      >
        <span>{props.triggerContent ?? props.triggerLabel ?? props.label}</span>
        {props.hideChevron ? null : (
          <span className="table-filter-trigger-icon" aria-hidden="true">
            <ChevronDownIcon />
          </span>
        )}
      </button>
      {open
        ? createPortal(
            <div
              ref={popoverRef}
              id={popoverId}
              className={`table-filter-popover${props.align === "start" ? " align-start" : ""}`}
              data-testid="table-filter-popover"
              style={popoverStyle}
            >
              {props.children}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
