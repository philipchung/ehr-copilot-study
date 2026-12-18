import { ReactNode, useEffect, useRef } from "react";

import { ChevronLeftIcon, XCircleIcon } from "../Icons";
import { useOptionalStudyAppTabStop } from "../focus/StudyAppTabScope";

export function SideDrawer(props: {
  title: string;
  handleLabel: string;
  compactHandle?: boolean;
  panelClassName?: string;
  open: boolean;
  registerHandleAsStudyAppTabStop?: boolean;
  trapFocusWhenOpen?: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  const { onToggle, open, trapFocusWhenOpen } = props;
  const handleRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLElement | null>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);
  const panelClassName = ["admin-side-drawer-panel", props.panelClassName]
    .filter(Boolean)
    .join(" ");
  useOptionalStudyAppTabStop({
    enabled: Boolean(props.registerHandleAsStudyAppTabStop) && !props.open,
    elementRef: handleRef,
    id: `side-drawer:${props.title}:handle`,
  });

  useEffect(() => {
    if (!open || !trapFocusWhenOpen) {
      return undefined;
    }

    const panel = panelRef.current;
    if (!panel) {
      return undefined;
    }

    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const frame = window.requestAnimationFrame(() => {
      const firstFocusable = getSideDrawerFocusableElements(panel)[0];
      (firstFocusable ?? panel).focus();
    });

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !panelRef.current) {
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        onToggle();
        return;
      }
      if (event.key !== "Tab") {
        return;
      }

      const focusable = getSideDrawerFocusableElements(panelRef.current);
      if (focusable.length === 0) {
        event.preventDefault();
        panelRef.current.focus();
        return;
      }

      const activeElement =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      const focusOutsidePanel =
        !activeElement || !panelRef.current.contains(activeElement);
      const first = focusable[0]!;
      const last = focusable[focusable.length - 1]!;

      if (event.shiftKey) {
        if (
          focusOutsidePanel ||
          activeElement === panelRef.current ||
          activeElement === first
        ) {
          event.preventDefault();
          last.focus();
        }
        return;
      }

      if (
        focusOutsidePanel ||
        activeElement === panelRef.current ||
        activeElement === last
      ) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      window.cancelAnimationFrame(frame);
      document.removeEventListener("keydown", handleKeyDown);
      const previouslyFocused = previouslyFocusedRef.current;
      if (previouslyFocused && document.contains(previouslyFocused)) {
        previouslyFocused.focus();
      }
    };
  }, [onToggle, open, trapFocusWhenOpen]);

  return (
    <div
      className={`admin-side-drawer ${props.open ? "open" : ""} ${props.compactHandle ? "compact-handle" : ""}`}
    >
      {props.open ? null : (
        <button
          ref={handleRef}
          type="button"
          className="admin-side-drawer-handle"
          aria-expanded={false}
          aria-label={`Show ${props.title}`}
          onClick={props.onToggle}
        >
          <span className="admin-side-drawer-handle-icon" aria-hidden="true">
            <ChevronLeftIcon />
          </span>
          {props.compactHandle ? null : (
            <span className="admin-side-drawer-handle-label">
              {props.handleLabel}
            </span>
          )}
        </button>
      )}
      <aside
        ref={panelRef}
        className={panelClassName}
        aria-label={props.title}
        aria-hidden={!props.open}
        aria-modal={props.open && props.trapFocusWhenOpen ? true : undefined}
        role={props.open && props.trapFocusWhenOpen ? "dialog" : undefined}
        tabIndex={props.open && props.trapFocusWhenOpen ? -1 : undefined}
      >
        <div className="admin-side-drawer-header">
          <h3>{props.title}</h3>
          <button
            type="button"
            className="panel-close-icon-button admin-side-drawer-close-button"
            aria-label={`Close ${props.title}`}
            title={`Close ${props.title}`}
            onClick={props.onToggle}
          >
            <XCircleIcon />
          </button>
        </div>
        {props.children}
      </aside>
    </div>
  );
}

function getSideDrawerFocusableElements(container: HTMLElement) {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      [
        "a[href]",
        "button:not([disabled])",
        "input:not([disabled])",
        "select:not([disabled])",
        "textarea:not([disabled])",
        '[tabindex]:not([tabindex="-1"])',
      ].join(", "),
    ),
  ).filter((element) => {
    if (element.hidden || element.getAttribute("aria-hidden") === "true") {
      return false;
    }
    const style = element.ownerDocument.defaultView?.getComputedStyle(element);
    return Boolean(
      style && style.display !== "none" && style.visibility !== "hidden",
    );
  });
}

export function SideDrawerSection(props: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="page-card field-stack admin-drawer-section">
      <div className="field-stack admin-drawer-section-copy">
        <h3>{props.title}</h3>
        {props.description ? (
          <p className="panel-context-label">{props.description}</p>
        ) : null}
      </div>
      {props.children}
    </section>
  );
}
