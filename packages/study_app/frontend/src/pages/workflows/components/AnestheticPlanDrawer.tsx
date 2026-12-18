import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import type {
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from "react";

import { HelpTip } from "../../../components/HelpTip";
import {
  ChevronDownIcon,
  ChevronUpIcon,
  MaximizeIcon,
  RestoreSizeIcon,
} from "../../../components/Icons";
import {
  ActionButton,
  ValidationFeedback,
  ValidationSummary,
} from "../../../components/common/PageScaffold";
import { MAX_PLAN_DRAWER_HEIGHT_RATIO } from "./workflowPersistence";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";

const PLAN_DRAWER_BOTTOM_SAFETY_BUFFER_PX = 32;

function waitForNextFrame() {
  return new Promise<void>((resolve) => {
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => resolve());
      return;
    }
    window.setTimeout(resolve, 0);
  });
}

export function computeEffectivePlanDrawerContentHeight(args: {
  ratio: number;
  viewportHeight: number;
  containerBottom: number;
  drawerTop: number;
  headerHeight: number;
  reclaimableBodyHeight?: number;
  bottomSafetyBuffer?: number;
}) {
  const desiredViewportHeight = Math.max(
    0,
    args.ratio * Math.max(args.viewportHeight, 0),
  );
  const availableContainerHeight =
    args.containerBottom -
    args.drawerTop +
    Math.max(args.reclaimableBodyHeight ?? 0, 0) -
    args.headerHeight -
    (args.bottomSafetyBuffer ?? PLAN_DRAWER_BOTTOM_SAFETY_BUFFER_PX);

  return Math.max(
    0,
    Math.round(Math.min(desiredViewportHeight, availableContainerHeight)),
  );
}

export function AnestheticPlanDrawer(props: {
  title: string;
  value: string;
  expanded: boolean;
  onToggle: () => void;
  help?: string;
  editable?: boolean;
  invalid?: boolean;
  onChange?: (next: string) => void;
  onEngage?: () => void;
  actionLabel?: string;
  actionHelp?: string;
  actionTestId?: string;
  textareaTestId?: string;
  actionDisabled?: boolean;
  actionPending?: boolean;
  actionPendingLabel?: string;
  onAction?: () => void | Promise<void>;
  dataFocusFieldId?: string;
  dataFocusFallbackOrder?: number;
  validation?: ValidationFeedback;
  tutorialAnchorId?: string;
  heightRatio: number;
  shortcutMaximized: boolean;
  onHeightRatioChange: (nextRatio: number) => void;
  onToggleHeightPreset: () => void;
}) {
  const contentId = useId();
  const [effectiveContentHeight, setEffectiveContentHeight] = useState<
    number | null
  >(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const headerRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  const resizeSessionRef = useRef<{
    startY: number;
    startRatio: number;
  } | null>(null);

  useLayoutEffect(() => {
    return () => {
      resizeCleanupRef.current?.();
      document.body.classList.remove("plan-drawer-resizing");
    };
  }, []);

  useLayoutEffect(() => {
    if (!props.expanded) {
      setEffectiveContentHeight(null);
      return;
    }

    const drawerElement = drawerRef.current;
    const headerElement = headerRef.current;
    if (!drawerElement || !headerElement) {
      setEffectiveContentHeight(null);
      return;
    }

    const shellElement = drawerElement.closest(".page-layout-shell");
    const bodyElement =
      shellElement instanceof HTMLElement
        ? shellElement.querySelector(".page-layout-body")
        : null;
    const measure = () => {
      const nextHeight = computeEffectivePlanDrawerContentHeight({
        ratio: props.heightRatio,
        viewportHeight: window.innerHeight,
        containerBottom:
          shellElement instanceof HTMLElement
            ? shellElement.getBoundingClientRect().bottom
            : window.innerHeight,
        drawerTop: drawerElement.getBoundingClientRect().top,
        headerHeight: headerElement.getBoundingClientRect().height,
        reclaimableBodyHeight:
          bodyElement instanceof HTMLElement
            ? bodyElement.getBoundingClientRect().height
            : 0,
      });
      setEffectiveContentHeight((current) =>
        current === nextHeight ? current : nextHeight,
      );
    };

    measure();

    const resizeObserver = new ResizeObserver(measure);
    resizeObserver.observe(headerElement);
    if (shellElement instanceof HTMLElement) {
      resizeObserver.observe(shellElement);
    }
    if (bodyElement instanceof HTMLElement) {
      resizeObserver.observe(bodyElement);
    }
    window.addEventListener("resize", measure);

    return () => {
      resizeObserver.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [props.expanded, props.heightRatio]);

  const stopResize = () => {
    resizeCleanupRef.current?.();
    resizeCleanupRef.current = null;
    resizeSessionRef.current = null;
    document.body.classList.remove("plan-drawer-resizing");
  };

  const updateDrawerHeight = (nextRatio: number) => {
    props.onHeightRatioChange(nextRatio);
  };

  const startResize = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (!props.expanded) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    stopResize();
    resizeSessionRef.current = {
      startY: event.clientY,
      startRatio: props.heightRatio,
    };
    document.body.classList.add("plan-drawer-resizing");
    const handlePointerMove = (moveEvent: PointerEvent) => {
      if (!resizeSessionRef.current) {
        return;
      }
      const deltaY = resizeSessionRef.current.startY - moveEvent.clientY;
      const nextRatio =
        resizeSessionRef.current.startRatio +
        deltaY / Math.max(window.innerHeight, 1);
      updateDrawerHeight(nextRatio);
    };
    const handlePointerUp = () => {
      stopResize();
    };
    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp, { once: true });
    window.addEventListener("pointercancel", handlePointerUp, { once: true });
    resizeCleanupRef.current = () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  };

  const nudgeDrawerHeight = (deltaRatio: number) => {
    updateDrawerHeight(props.heightRatio + deltaRatio);
  };

  const toggleDrawerHeightPreset = () => {
    props.onToggleHeightPreset();
  };

  const drawerAtMaxHeight = props.heightRatio === MAX_PLAN_DRAWER_HEIGHT_RATIO;
  const actionPending = Boolean(props.actionPending);
  const actionButtonLabel =
    actionPending && props.actionPendingLabel
      ? props.actionPendingLabel
      : props.actionLabel;
  const resizeShortcutLabel = drawerAtMaxHeight
    ? props.shortcutMaximized
      ? `Restore ${props.title} drawer size`
      : `Set ${props.title} drawer to minimum height`
    : `Maximize ${props.title} drawer height`;
  const handleResizeHandleKeyDown = (
    event: ReactKeyboardEvent<HTMLElement>,
  ) => {
    if (event.key === "ArrowUp") {
      event.preventDefault();
      nudgeDrawerHeight(0.02);
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      nudgeDrawerHeight(-0.02);
    }
  };
  const handleToggleKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
  ) => {
    if (event.key !== "Enter" && event.key !== " ") {
      return;
    }
    event.preventDefault();
    props.onToggle();
  };

  const drawerStyle =
    props.expanded && effectiveContentHeight !== null
      ? ({
          "--plan-drawer-effective-content-height": `${effectiveContentHeight}px`,
        } as CSSProperties)
      : undefined;
  const showCollapsedActionChip =
    !props.expanded && Boolean(props.editable) && Boolean(props.actionLabel);
  const focusPlanTextarea = useCallback(async () => {
    if (!props.editable) {
      return false;
    }
    if (!props.expanded) {
      props.onToggle();
      await waitForNextFrame();
      await waitForNextFrame();
    }
    const textarea = textareaRef.current;
    if (!textarea || textarea.disabled || !textarea.isConnected) {
      return false;
    }
    textarea.scrollIntoView({ behavior: "smooth", block: "center" });
    textarea.focus({ preventScroll: true });
    return document.activeElement === textarea;
  }, [props.editable, props.expanded, props.onToggle]);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId) && Boolean(props.editable),
    elementRef: textareaRef,
    fallbackOrder: props.dataFocusFallbackOrder ?? 0,
    fieldId: props.dataFocusFieldId ?? "plan.text",
    focus: focusPlanTextarea,
  });

  return (
    <div
      ref={drawerRef}
      className={`page-card page-card-fill bottom-drawer plan-drawer ${
        props.expanded ? "expanded" : ""
      }`}
      data-tutorial-anchor={props.tutorialAnchorId}
      style={drawerStyle}
    >
      {props.expanded ? (
        <button
          type="button"
          aria-label="Resize anesthetic plan drawer"
          className="plan-drawer-resize-handle"
          tabIndex={-1}
          onPointerDown={startResize}
          onKeyDown={handleResizeHandleKeyDown}
        />
      ) : null}
      <div ref={headerRef} className="bottom-drawer-header">
        <div className="bottom-drawer-header-left">
          {showCollapsedActionChip ? (
            <button
              type="button"
              className="bottom-drawer-action-chip"
              aria-controls={contentId}
              aria-expanded={props.expanded}
              onClick={props.onToggle}
            >
              Open to submit
            </button>
          ) : null}
        </div>
        <button
          type="button"
          className={`bottom-drawer-toggle ${
            props.expanded ? "bottom-drawer-toggle--expanded" : ""
          }`.trim()}
          aria-controls={contentId}
          aria-expanded={props.expanded}
          onClick={props.onToggle}
          onKeyDown={handleToggleKeyDown}
        >
          <span className="bottom-drawer-toggle-center">
            <span className="bottom-drawer-toggle-title">{props.title}</span>
            <span className="bottom-drawer-toggle-icon" aria-hidden="true">
              {props.expanded ? <ChevronDownIcon /> : <ChevronUpIcon />}
            </span>
          </span>
        </button>
        <div className="bottom-drawer-header-actions">
          {props.help ? (
            <span className="bottom-drawer-help">
              <HelpTip text={props.help} label={`${props.title} help`} />
            </span>
          ) : null}
          {props.expanded ? (
            <button
              type="button"
              className="bottom-drawer-header-button"
              aria-label={resizeShortcutLabel}
              data-drawer-shortcut={drawerAtMaxHeight ? "restore" : "maximize"}
              onClick={toggleDrawerHeightPreset}
            >
              <span
                className="bottom-drawer-header-button-icon"
                aria-hidden="true"
              >
                {drawerAtMaxHeight ? <RestoreSizeIcon /> : <MaximizeIcon />}
              </span>
            </button>
          ) : null}
        </div>
      </div>
      <div
        id={contentId}
        className="bottom-drawer-content plan-drawer-content"
        aria-hidden={!props.expanded}
      >
        <div className="plan-drawer-scroll-body">
          {props.editable ? (
            <>
              <textarea
                ref={textareaRef}
                data-testid={props.textareaTestId}
                className={`plan-drawer-textarea ${
                  props.invalid ? "field-invalid" : ""
                }`.trim()}
                data-invalid={props.invalid ? "true" : undefined}
                value={props.value}
                onFocus={() => {
                  dataFocus.focusProps.onFocus();
                  props.onEngage?.();
                }}
                onChange={(event) => {
                  dataFocus.focusProps.onChange();
                  props.onChange?.(event.target.value);
                }}
              />
            </>
          ) : (
            <div className="readonly-block plan-drawer-readonly">
              {props.value.trim().length ? props.value : "No content recorded."}
            </div>
          )}
        </div>
        {props.actionLabel || props.validation ? (
          <div className="plan-drawer-footer">
            {props.actionLabel ? (
              <div
                className="plan-drawer-actions"
                aria-busy={actionPending ? "true" : undefined}
              >
                <ActionButton
                  label={actionButtonLabel ?? props.actionLabel}
                  help={props.actionHelp}
                  testId={props.actionTestId}
                  disabled={props.actionDisabled || actionPending}
                  onEngage={props.onEngage}
                  onClick={props.onAction}
                />
              </div>
            ) : null}
            {props.validation ? (
              <ValidationSummary feedback={props.validation} />
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
