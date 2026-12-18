import {
  type CSSProperties,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { createPortal } from "react-dom";

import { XCircleIcon } from "../../../components/Icons";

type NudgePlacement = "below" | "above";

type DashboardAnesANudgePopoverProps = {
  anchorElement: HTMLElement | null;
  isOpen: boolean;
  message: string;
  onDismiss: () => void;
};

type PopoverStyle = CSSProperties & {
  "--dashboard-anes-a-nudge-arrow-left"?: string;
};

export function DashboardAnesANudgePopover(props: DashboardAnesANudgePopoverProps) {
  const { anchorElement, isOpen, onDismiss } = props;
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const [popoverStyle, setPopoverStyle] = useState<PopoverStyle>({
    left: 0,
    top: 0,
    visibility: "hidden",
  });
  const [placement, setPlacement] = useState<NudgePlacement>("below");

  const updatePosition = useCallback(() => {
    const anchor = anchorElement;
    const popover = popoverRef.current;
    if (!anchor || !popover) {
      return;
    }

    const viewportPadding = 12;
    const gap = 12;
    const maxWidth = Math.min(340, Math.max(220, window.innerWidth - viewportPadding * 2));
    popover.style.maxWidth = `${maxWidth}px`;

    const anchorRect = anchor.getBoundingClientRect();
    const popoverRect = popover.getBoundingClientRect();
    const anchorCenterX = anchorRect.left + anchorRect.width / 2;
    const nextPlacement =
      anchorRect.bottom + gap + popoverRect.height <= window.innerHeight - viewportPadding
        ? "below"
        : "above";

    let left = anchorCenterX - popoverRect.width / 2;
    left = Math.max(
      viewportPadding,
      Math.min(window.innerWidth - popoverRect.width - viewportPadding, left),
    );

    const rawTop =
      nextPlacement === "below"
        ? anchorRect.bottom + gap
        : anchorRect.top - gap - popoverRect.height;
    const top = Math.max(
      viewportPadding,
      Math.min(window.innerHeight - popoverRect.height - viewportPadding, rawTop),
    );
    const arrowLeft = Math.max(18, Math.min(popoverRect.width - 18, anchorCenterX - left));

    setPlacement(nextPlacement);
    setPopoverStyle({
      left,
      top,
      maxWidth,
      visibility: "visible",
      "--dashboard-anes-a-nudge-arrow-left": `${arrowLeft}px`,
    });
  }, [anchorElement]);

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        anchorElement?.contains(target) ||
        popoverRef.current?.contains(target)
      ) {
        return;
      }
      onDismiss();
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onDismiss();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [anchorElement, isOpen, onDismiss]);

  useLayoutEffect(() => {
    if (!isOpen || !anchorElement) {
      return undefined;
    }

    // Position before paint so the popover never reaches the accessibility
    // tree while it is still hidden.
    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [anchorElement, isOpen, updatePosition]);

  if (!isOpen || !anchorElement) {
    return null;
  }

  const popoverNode = (
    <div
      ref={popoverRef}
      className={`dashboard-anes-a-nudge-popover is-${placement}`}
      data-testid="dashboard-anes-a-nudge-popover"
      role="dialog"
      aria-label="Anes-A case contribution reminder"
      style={popoverStyle}
    >
      <div className="dashboard-anes-a-nudge-arrow" aria-hidden="true" />
      <p>{props.message}</p>
      <button
        type="button"
        className="dashboard-anes-a-nudge-close"
        aria-label="Dismiss Anes-A case reminder"
        onClick={props.onDismiss}
      >
        <XCircleIcon />
      </button>
    </div>
  );

  return typeof document !== "undefined"
    ? createPortal(popoverNode, document.body)
    : popoverNode;
}
