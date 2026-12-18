import {
  type CSSProperties,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { createPortal } from "react-dom";

export function HelpTip(props: { text: string; content?: ReactNode; label?: string; icon?: 'question' | 'info'; tabIndex?: number; wide?: boolean }) {
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const bubbleRef = useRef<HTMLDivElement | null>(null);
  const closeTimeoutRef = useRef<number | null>(null);
  const tooltipId = useId();
  const [isOpen, setIsOpen] = useState(false);
  const [isPinned, setIsPinned] = useState(false);
  const [bubbleStyle, setBubbleStyle] = useState<CSSProperties>({});

  const clearCloseTimeout = useCallback(() => {
    if (closeTimeoutRef.current !== null) {
      window.clearTimeout(closeTimeoutRef.current);
      closeTimeoutRef.current = null;
    }
  }, []);

  const closeBubble = useCallback(() => {
    clearCloseTimeout();
    setIsOpen(false);
    setIsPinned(false);
  }, [clearCloseTimeout]);

  const openPreview = useCallback(() => {
    clearCloseTimeout();
    setIsOpen(true);
    setIsPinned(false);
  }, [clearCloseTimeout]);

  const togglePinned = useCallback(() => {
    clearCloseTimeout();
    const nextPinned = !(isOpen && isPinned);
    setIsOpen(nextPinned);
    setIsPinned(nextPinned);
  }, [clearCloseTimeout, isOpen, isPinned]);

  const scheduleClose = useCallback(() => {
    clearCloseTimeout();
    if (isPinned) {
      return;
    }
    closeTimeoutRef.current = window.setTimeout(() => {
      const activeElement = document.activeElement;
      if (
        triggerRef.current?.contains(activeElement) ||
        bubbleRef.current?.contains(activeElement)
      ) {
        return;
      }
      closeBubble();
    }, 110);
  }, [clearCloseTimeout, closeBubble, isPinned]);

  useEffect(() => {
    return () => clearCloseTimeout();
  }, [clearCloseTimeout]);

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        bubbleRef.current?.contains(target)
      ) {
        return;
      }
      closeBubble();
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        closeBubble();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [closeBubble, isOpen]);

  useLayoutEffect(() => {
    if (!isOpen) {
      return;
    }

    const updatePosition = () => {
      const trigger = triggerRef.current;
      const bubble = bubbleRef.current;
      if (!trigger || !bubble) {
        return;
      }

      const margin = 12;
      const gap = 10;
      const triggerRect = trigger.getBoundingClientRect();
      const maxWidth = Math.min(props.wide ? 520 : 320, Math.max(180, window.innerWidth - margin * 2));
      bubble.style.maxWidth = `${maxWidth}px`;
      const bubbleRect = bubble.getBoundingClientRect();

      const fitsRight = triggerRect.right + gap + bubbleRect.width <= window.innerWidth - margin;
      const fitsLeft = triggerRect.left - gap - bubbleRect.width >= margin;

      let left = fitsRight
        ? triggerRect.right + gap
        : fitsLeft
          ? triggerRect.left - bubbleRect.width - gap
          : triggerRect.left + triggerRect.width / 2 - bubbleRect.width / 2;
      let top = triggerRect.top + triggerRect.height / 2 - bubbleRect.height / 2;

      left = Math.max(margin, Math.min(window.innerWidth - bubbleRect.width - margin, left));
      top = Math.max(margin, Math.min(window.innerHeight - bubbleRect.height - margin, top));

      setBubbleStyle({
        left: `${left}px`,
        top: `${top}px`,
        maxWidth: `${maxWidth}px`,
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
  }, [isOpen, props.wide]);

  const bubbleNode = (
    <div
      id={tooltipId}
      ref={bubbleRef}
      className={`help-tip-bubble${props.icon === 'info' ? ' help-tip-bubble--info' : ''}${props.wide ? ' help-tip-bubble--wide' : ''}${isPinned ? " is-pinned" : ""}`}
      data-testid="help-tip-bubble"
      role="dialog"
      aria-label={props.label ?? "Help"}
      style={bubbleStyle}
      onMouseEnter={clearCloseTimeout}
      onMouseLeave={scheduleClose}
      onFocus={clearCloseTimeout}
      onBlur={scheduleClose}
    >
      {props.content ?? props.text}
    </div>
  );

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="help-tip-wrap"
        data-testid="help-tip-trigger"
        tabIndex={props.tabIndex ?? -1}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={props.label ?? props.text}
        aria-describedby={isOpen ? tooltipId : undefined}
        onMouseEnter={openPreview}
        onMouseLeave={scheduleClose}
        onClick={togglePinned}
      >
        <span className="help-tip" aria-hidden="true">
          {props.icon === 'info' ? 'i' : '?'}
        </span>
      </button>
      {isOpen &&
        (typeof document !== "undefined" ? createPortal(bubbleNode, document.body) : bubbleNode)}
    </>
  );
}
