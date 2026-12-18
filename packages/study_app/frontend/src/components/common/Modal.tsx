import { ReactNode, useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

export function Modal(props: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  actionLabel?: string;
  headerAside?: ReactNode;
  onAction?: () => void;
  blocking?: boolean;
  wide?: boolean;
  side?: "right";
  panelClassName?: string;
  initialFocusSelector?: string;
}) {
  const {
    actionLabel,
    blocking,
    children,
    headerAside,
    initialFocusSelector,
    onAction,
    onClose,
    panelClassName,
    side,
    title,
    wide,
  } = props;
  const panelRef = useRef<HTMLDivElement | null>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  const titleId = useId();

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const panel = panelRef.current;
    if (!panel) {
      return;
    }

    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    const focusTarget = getInitialFocusTarget(panel, initialFocusSelector) ?? panel;
    focusTarget.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (!isTopMostModalPanel(panel)) {
        return;
      }
      if (event.key === "Escape" && !blocking) {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (handleModalButtonArrowKey(event, panel)) {
        return;
      }
      if (event.key !== "Tab") {
        return;
      }

      const focusable = getFocusableElements(panel);
      if (focusable.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }

      const first = focusable[0]!;
      const last = focusable[focusable.length - 1]!;
      const activeElement =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      const focusOutsidePanel = !activeElement || !panel.contains(activeElement);

      if (event.shiftKey) {
        if (focusOutsidePanel || activeElement === panel || activeElement === first) {
          event.preventDefault();
          last.focus();
        }
        return;
      }

      if (focusOutsidePanel || activeElement === panel || activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      const previouslyFocused = previouslyFocusedRef.current;
      if (previouslyFocused && document.contains(previouslyFocused)) {
        previouslyFocused.focus();
      }
    };
  }, [blocking, initialFocusSelector]);

  useEffect(() => {
    const body = document.body;
    const openCount = Number.parseInt(body.dataset.modalOpenCount ?? "0", 10) || 0;
    body.dataset.modalOpenCount = String(openCount + 1);
    body.classList.add("modal-open");

    return () => {
      const nextCount = Math.max(
        0,
        (Number.parseInt(body.dataset.modalOpenCount ?? "1", 10) || 1) - 1,
      );
      if (nextCount === 0) {
        delete body.dataset.modalOpenCount;
        body.classList.remove("modal-open");
        return;
      }
      body.dataset.modalOpenCount = String(nextCount);
    };
  }, []);

  const content = (
    <div
      className={[
        "modal-overlay",
        blocking ? "modal-overlay-blocking" : "",
      ]
        .filter(Boolean)
        .join(" ")}
      role="presentation"
      onClick={blocking ? undefined : onClose}
    >
      <div
        ref={panelRef}
        className={[
          "modal-panel",
          wide ? "modal-panel-wide" : "",
          side === "right" ? "modal-panel-side-right" : "",
          panelClassName ?? "",
        ]
          .filter(Boolean)
          .join(" ")}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="modal-header">
          <h3 id={titleId}>{title}</h3>
          <div className="modal-header-actions">
            {headerAside}
            {actionLabel && onAction ? (
              <button type="button" className="ghost-button" onClick={onAction}>
                {actionLabel}
              </button>
            ) : null}
          </div>
        </div>
        {children}
      </div>
    </div>
  );

  if (typeof document === "undefined") {
    return content;
  }

  return createPortal(content, document.body);
}

function getFocusableElements(container: HTMLElement) {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      [
        'a[href]',
        'button:not([disabled])',
        'input:not([disabled])',
        'select:not([disabled])',
        'textarea:not([disabled])',
        '[tabindex]:not([tabindex="-1"])',
      ].join(", "),
    ),
  ).filter((element) => !element.hasAttribute("hidden") && element.getAttribute("aria-hidden") !== "true");
}

function getInitialFocusTarget(container: HTMLElement, selector: string | undefined) {
  const focusable = getFocusableElements(container);
  if (selector) {
    const selected = container.querySelector<HTMLElement>(selector);
    if (selected && focusable.includes(selected)) {
      return selected;
    }
  }
  return focusable[0] ?? null;
}

function isTopMostModalPanel(panel: HTMLElement) {
  const openPanels = Array.from(
    document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]'),
  );
  return openPanels.at(-1) === panel;
}

function handleModalButtonArrowKey(event: KeyboardEvent, panel: HTMLElement) {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
    return false;
  }
  const activeElement =
    document.activeElement instanceof HTMLElement ? document.activeElement : null;
  if (!activeElement || !panel.contains(activeElement) || !isArrowNavigableButton(activeElement)) {
    return false;
  }

  const buttonGroup =
    activeElement.closest<HTMLElement>(
      "[data-modal-arrow-group], .modal-actions, .table-actions, .modal-header-actions",
    ) ?? panel;
  const buttons = getArrowNavigableButtons(buttonGroup).filter((button) =>
    panel.contains(button),
  );
  if (buttons.length < 2) {
    return false;
  }

  const currentIndex = buttons.indexOf(activeElement);
  if (currentIndex === -1) {
    return false;
  }

  event.preventDefault();
  const offset = event.key === "ArrowRight" ? 1 : -1;
  const nextIndex = (currentIndex + offset + buttons.length) % buttons.length;
  buttons[nextIndex]?.focus();
  return true;
}

function getArrowNavigableButtons(container: HTMLElement) {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      [
        'button:not([disabled])',
        '[role="button"]:not([aria-disabled="true"])',
      ].join(", "),
    ),
  ).filter(isVisibleElement);
}

function isArrowNavigableButton(element: HTMLElement) {
  if (element.tagName.toLowerCase() === "button") {
    return !element.hasAttribute("disabled");
  }
  return element.getAttribute("role") === "button" && element.getAttribute("aria-disabled") !== "true";
}

function isVisibleElement(element: HTMLElement) {
  return (
    !element.hasAttribute("hidden") &&
    element.getAttribute("aria-hidden") !== "true"
  );
}
