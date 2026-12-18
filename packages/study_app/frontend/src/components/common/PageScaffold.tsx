import {
  type CSSProperties,
  type FocusEventHandler,
  type KeyboardEventHandler,
  ReactNode,
  type Ref,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { HelpTip } from "../HelpTip";
import { MaximizeIcon } from "../Icons";
import { BreadcrumbItem, PageNavBar } from "../PageNavBar";
import type { CompactInfoRow } from "../../pageUtils";

export type HeaderBadge = {
  label: string;
  onClick?: () => void | Promise<void>;
  title?: string;
  testId?: string;
  tone?: "locked" | "assigned" | "unassigned" | "not-applicable" | "danger";
};

export type ValidationFeedback = {
  message: string | null;
  items: string[];
  sectionKeys: string[];
  controlKeys: string[];
};

type BadgePlacement = "above-title" | "subtitle-inline" | "title-inline";
export type WorkflowHeaderMode = "expanded" | "collapsed" | "expanded-by-user";
type HeaderActionsPlacement = "inline" | "corner";

export type WorkflowCompactHeader = {
  title: string;
  statusContent?: ReactNode;
  badges?: Array<string | HeaderBadge>;
  forceCompact?: boolean;
  detailsLabel?: string;
};

export type WorkflowHeaderControl = {
  mode: WorkflowHeaderMode;
  onModeChange: (nextMode: WorkflowHeaderMode) => void;
};

const WORKFLOW_HEADER_COLLAPSE_THRESHOLD = 40;
const WORKFLOW_HEADER_EXPAND_THRESHOLD = 12;

function elementCanScroll(element: HTMLElement | null) {
  if (!element || typeof window === "undefined") {
    return false;
  }
  const computedStyle = window.getComputedStyle(element);
  return (
    element.scrollTop > 0 ||
    (!["visible", "hidden"].includes(computedStyle.overflowY) &&
      element.scrollHeight > element.clientHeight + 1)
  );
}

function getWorkflowHeaderModeFromScroll(scrollY: number) {
  if (scrollY >= WORKFLOW_HEADER_COLLAPSE_THRESHOLD) {
    return "collapsed" as const;
  }
  if (scrollY <= WORKFLOW_HEADER_EXPAND_THRESHOLD) {
    return "expanded" as const;
  }
  return null;
}

export function PageLayout(props: {
  title: string;
  description?: string;
  titleHelp?: string;
  children?: ReactNode;
  footerContent?: ReactNode;
  boundedScroll?: boolean;
  preserveBoundedScrollOnMobile?: boolean;
  scrollResetKey?: string | number | null;
  badge?: string | null;
  badges?: Array<string | HeaderBadge>;
  breadcrumbs?: BreadcrumbItem[];
  beforeNavigate?: () => boolean | Promise<boolean>;
  navigationRoot?: boolean;
  showNavControls?: boolean;
  wide?: boolean;
  narrow?: boolean;
  drawerInset?: boolean;
  stickyHeaderContent?: ReactNode;
  headerActions?: ReactNode;
  headerActionsPlacement?: HeaderActionsPlacement;
  hideHeader?: boolean;
  badgePlacement?: BadgePlacement;
  workflowCompactHeader?: WorkflowCompactHeader;
  workflowHeaderControl?: WorkflowHeaderControl;
}) {
  const stickyHeaderRef = useRef<HTMLDivElement | null>(null);
  const boundedBodyRef = useRef<HTMLDivElement | null>(null);
  const footerRef = useRef<HTMLDivElement | null>(null);
  const containerRef = useRef<HTMLElement | null>(null);
  const [stickyHeaderHeight, setStickyHeaderHeight] = useState(0);
  const [footerHeight, setFooterHeight] = useState(0);
  const [uncontrolledWorkflowHeaderMode, setUncontrolledWorkflowHeaderMode] =
    useState<WorkflowHeaderMode>("expanded");
  const hasInitializedCompactHeaderRef = useRef(false);
  const previousForceCompactRef = useRef(false);
  const lastWorkflowScrollTopRef = useRef(0);
  const lastTouchYRef = useRef<number | null>(null);
  const badgePlacement = props.badgePlacement ?? "above-title";
  const headerActionsPlacement = props.headerActionsPlacement ?? "inline";
  const workflowHeaderControl = props.workflowHeaderControl;
  const controlledWorkflowHeader = workflowHeaderControl !== undefined;
  const workflowHeaderMode = controlledWorkflowHeader
    ? workflowHeaderControl.mode
    : uncontrolledWorkflowHeaderMode;
  const workflowHeaderModeRef = useRef(workflowHeaderMode);
  workflowHeaderModeRef.current = workflowHeaderMode;
  const onWorkflowHeaderModeChangeRef = useRef(
    workflowHeaderControl?.onModeChange,
  );
  onWorkflowHeaderModeChangeRef.current = workflowHeaderControl?.onModeChange;
  const setWorkflowHeaderMode = useCallback(
    (
      nextMode:
        | WorkflowHeaderMode
        | ((current: WorkflowHeaderMode) => WorkflowHeaderMode),
    ) => {
      if (controlledWorkflowHeader) {
        const resolvedMode =
          typeof nextMode === "function"
            ? nextMode(workflowHeaderModeRef.current)
            : nextMode;
        if (resolvedMode !== workflowHeaderModeRef.current) {
          onWorkflowHeaderModeChangeRef.current?.(resolvedMode);
        }
        return;
      }
      setUncontrolledWorkflowHeaderMode(nextMode);
    },
    [controlledWorkflowHeader],
  );
  const normalizeBadges = (badgeList?: Array<string | HeaderBadge>) =>
    (badgeList && badgeList.length > 0 ? badgeList : [])
      .map((badge) => (typeof badge === "string" ? { label: badge } : badge))
      .filter((badge) => Boolean(badge.label.trim()));
  const badges = normalizeBadges(
    props.badges && props.badges.length > 0
      ? props.badges
      : props.badge
        ? [props.badge]
        : [],
  );
  const compactHeaderBadges = normalizeBadges(
    props.workflowCompactHeader?.badges,
  );
  const renderBadgeList = (badgeList: HeaderBadge[], className?: string) =>
    badgeList.length ? (
      <div className={["status-chip-row", className].filter(Boolean).join(" ")}>
        {badgeList.map((badge) => {
          const badgeClassName = [
            "status-chip",
            badge.tone ? `status-${badge.tone}` : null,
          ]
            .filter(Boolean)
            .join(" ");
          return badge.onClick ? (
            <button
              key={badge.label}
              type="button"
              className={`${badgeClassName} status-chip-button`}
              title={badge.title}
              data-testid={badge.testId}
              onClick={() => void badge.onClick?.()}
            >
              {badge.label}
            </button>
          ) : (
            <div
              key={badge.label}
              className={badgeClassName}
              title={badge.title}
              data-testid={badge.testId}
            >
              {badge.label}
            </div>
          );
        })}
      </div>
    ) : null;
  const renderBadges = (className?: string) =>
    renderBadgeList(badges, className);
  const compactHeaderAvailable = Boolean(
    props.workflowCompactHeader && props.stickyHeaderContent,
  );
  const showCompactHeader =
    compactHeaderAvailable && workflowHeaderMode === "collapsed";
  const readWorkflowScrollTop = () => {
    const boundedBody = boundedBodyRef.current;
    if (elementCanScroll(boundedBody)) {
      return boundedBody?.scrollTop ?? 0;
    }
    const contentScrollRegion = containerRef.current?.closest(
      ".content-scroll-region",
    );
    if (
      contentScrollRegion instanceof HTMLElement &&
      elementCanScroll(contentScrollRegion)
    ) {
      return contentScrollRegion.scrollTop;
    }
    if (typeof window === "undefined") {
      return 0;
    }
    return window.scrollY;
  };
  const setHeaderModeFromScroll = (scrollY: number) => {
    const nextMode = getWorkflowHeaderModeFromScroll(scrollY);
    if (nextMode) {
      setWorkflowHeaderMode((current) =>
        current === nextMode ? current : nextMode,
      );
    }
  };
  const requestUserExpandedHeader = () => {
    setWorkflowHeaderMode((current) =>
      current === "expanded-by-user" ? current : "expanded-by-user",
    );
  };
  const compactHeaderNode = props.workflowCompactHeader ? (
    <div
      className="page-workflow-compact-header"
      data-testid="page-header-compact"
    >
      <div className="page-workflow-compact-header-top">
        <div className="page-workflow-compact-header-nav">
          <PageNavBar
            breadcrumbs={
              props.breadcrumbs?.length
                ? props.breadcrumbs
                : [{ label: props.workflowCompactHeader.title }]
            }
            beforeNavigate={props.beforeNavigate}
            navigationRoot={props.navigationRoot}
            showNavControls={props.showNavControls}
          />
        </div>
        {props.headerActions ? (
          <div className="page-workflow-compact-header-actions">
            {props.headerActions}
          </div>
        ) : null}
        <button
          type="button"
          className="ghost-button page-workflow-compact-details-button"
          data-testid="page-header-details-button"
          aria-label={
            props.workflowCompactHeader.detailsLabel ?? "Expand header details"
          }
          onClick={requestUserExpandedHeader}
        >
          <MaximizeIcon className="page-workflow-compact-details-icon" />
        </button>
      </div>
      {props.workflowCompactHeader.statusContent ||
      compactHeaderBadges.length ? (
        <div className="page-workflow-compact-header-meta">
          {props.workflowCompactHeader.statusContent ? (
            <div className="page-workflow-compact-header-status">
              {props.workflowCompactHeader.statusContent}
            </div>
          ) : null}
          {renderBadgeList(
            compactHeaderBadges,
            "page-workflow-compact-header-badges",
          )}
        </div>
      ) : null}
    </div>
  ) : null;
  const showHeader =
    !props.hideHeader &&
    (Boolean(props.breadcrumbs?.length) ||
      badges.length > 0 ||
      Boolean(props.title.trim()) ||
      Boolean(props.titleHelp) ||
      Boolean(props.description) ||
      Boolean(props.headerActions) ||
      Boolean(props.stickyHeaderContent));
  const expandedHeaderNode = (
    <>
      {props.breadcrumbs?.length ? (
        <PageNavBar
          breadcrumbs={props.breadcrumbs}
          beforeNavigate={props.beforeNavigate}
          navigationRoot={props.navigationRoot}
          showNavControls={props.showNavControls}
        />
      ) : null}
      <header>
        {badgePlacement === "above-title" ? renderBadges() : null}
        <div
          className={`page-header-title-row${
            props.headerActions && headerActionsPlacement === "corner"
              ? " page-header-title-row-corner-actions"
              : ""
          }`}
        >
          <div
            className={`page-header-title-block${
              props.headerActions && headerActionsPlacement === "corner"
                ? " page-header-title-block-corner-actions"
                : ""
            }`}
          >
            <div className="page-header-title-inline">
              <h2>{props.title}</h2>
              {props.titleHelp ? (
                <HelpTip text={props.titleHelp} label={`${props.title} help`} />
              ) : null}
              {badgePlacement === "title-inline"
                ? renderBadges("page-header-title-badges")
                : null}
            </div>
            {props.description ||
            (badgePlacement === "subtitle-inline" && badges.length) ? (
              <div className="page-header-subtitle-row">
                {props.description ? (
                  <p className="page-header-description">{props.description}</p>
                ) : null}
                {badgePlacement === "subtitle-inline"
                  ? renderBadges("page-header-subtitle-badges")
                  : null}
              </div>
            ) : null}
          </div>
          {props.headerActions ? (
            <div
              className={`page-header-actions${
                headerActionsPlacement === "corner"
                  ? " page-header-actions-corner"
                  : ""
              }`}
            >
              {props.headerActions}
            </div>
          ) : null}
        </div>
      </header>
      {props.stickyHeaderContent}
    </>
  );
  const useBoundedLayout = props.boundedScroll === true;
  useEffect(() => {
    if (!compactHeaderAvailable) {
      hasInitializedCompactHeaderRef.current = false;
      previousForceCompactRef.current = false;
      lastWorkflowScrollTopRef.current = 0;
      lastTouchYRef.current = null;
      setWorkflowHeaderMode((current) =>
        current === "expanded" ? current : "expanded",
      );
      return;
    }
    const scrollTop = readWorkflowScrollTop();
    const forceCompact = Boolean(props.workflowCompactHeader?.forceCompact);
    const forceCompactJustEnabled =
      forceCompact && !previousForceCompactRef.current;

    if (
      (forceCompact && !hasInitializedCompactHeaderRef.current) ||
      forceCompactJustEnabled
    ) {
      setWorkflowHeaderMode((current) =>
        current === "collapsed" ? current : "collapsed",
      );
    } else if (!forceCompact) {
      setHeaderModeFromScroll(scrollTop);
    }

    lastWorkflowScrollTopRef.current = scrollTop;
    previousForceCompactRef.current = forceCompact;
    hasInitializedCompactHeaderRef.current = true;
  }, [
    compactHeaderAvailable,
    props.workflowCompactHeader?.forceCompact,
    setWorkflowHeaderMode,
    useBoundedLayout,
  ]);
  useEffect(() => {
    if (!compactHeaderAvailable || typeof window === "undefined") {
      return;
    }
    lastWorkflowScrollTopRef.current = readWorkflowScrollTop();
    const expandHeaderAtTop = () => {
      if (readWorkflowScrollTop() <= WORKFLOW_HEADER_EXPAND_THRESHOLD) {
        requestUserExpandedHeader();
      }
    };
    const handleScroll = () => {
      const currentScrollTop = readWorkflowScrollTop();
      const previousScrollTop = lastWorkflowScrollTopRef.current;
      const scrollDelta = currentScrollTop - previousScrollTop;
      const forceCompact = Boolean(props.workflowCompactHeader?.forceCompact);

      const currentWorkflowHeaderMode = workflowHeaderModeRef.current;

      if (currentWorkflowHeaderMode === "expanded-by-user") {
        if (scrollDelta > 0) {
          setWorkflowHeaderMode((current) =>
            current === "collapsed" ? current : "collapsed",
          );
        } else if (
          !forceCompact &&
          currentScrollTop <= WORKFLOW_HEADER_EXPAND_THRESHOLD
        ) {
          setWorkflowHeaderMode((current) =>
            current === "expanded" ? current : "expanded",
          );
        }
      } else if (forceCompact) {
        if (
          scrollDelta < 0 &&
          currentScrollTop <= WORKFLOW_HEADER_EXPAND_THRESHOLD
        ) {
          requestUserExpandedHeader();
        } else if (currentWorkflowHeaderMode !== "collapsed") {
          setWorkflowHeaderMode((current) =>
            current === "collapsed" ? current : "collapsed",
          );
        }
      } else {
        setHeaderModeFromScroll(currentScrollTop);
      }

      lastWorkflowScrollTopRef.current = currentScrollTop;
    };
    const handleWheel: EventListener = (event) => {
      if (!(event instanceof WheelEvent)) {
        return;
      }
      if (event.deltaY < 0) {
        expandHeaderAtTop();
      }
    };
    const handleTouchStart: EventListener = (event) => {
      if (!(event instanceof TouchEvent)) {
        return;
      }
      const touch = event.touches[0];
      lastTouchYRef.current = touch?.clientY ?? null;
    };
    const handleTouchMove: EventListener = (event) => {
      if (!(event instanceof TouchEvent)) {
        return;
      }
      const touch = event.touches[0];
      if (!touch) {
        return;
      }
      const previousTouchY = lastTouchYRef.current;
      lastTouchYRef.current = touch.clientY;
      if (previousTouchY !== null && touch.clientY > previousTouchY) {
        expandHeaderAtTop();
      }
    };
    const clearTouchTracking = () => {
      lastTouchYRef.current = null;
    };
    const boundedBody = boundedBodyRef.current;
    const contentScrollRegion = containerRef.current?.closest(
      ".content-scroll-region",
    );
    const eventTargets: EventTarget[] = [window];
    if (boundedBody) {
      eventTargets.push(boundedBody);
    }
    if (
      contentScrollRegion instanceof HTMLElement &&
      contentScrollRegion !== boundedBody
    ) {
      eventTargets.push(contentScrollRegion);
    }

    window.addEventListener("scroll", handleScroll, { passive: true });
    window.addEventListener("resize", handleScroll);
    for (const target of eventTargets) {
      target.addEventListener("wheel", handleWheel, { passive: true });
      target.addEventListener("touchstart", handleTouchStart, {
        passive: true,
      });
      target.addEventListener("touchmove", handleTouchMove, { passive: true });
      target.addEventListener("touchend", clearTouchTracking, {
        passive: true,
      });
      target.addEventListener("touchcancel", clearTouchTracking, {
        passive: true,
      });
    }
    boundedBody?.addEventListener("scroll", handleScroll, { passive: true });
    if (contentScrollRegion instanceof HTMLElement) {
      contentScrollRegion.addEventListener("scroll", handleScroll, {
        passive: true,
      });
    }
    return () => {
      window.removeEventListener("scroll", handleScroll);
      window.removeEventListener("resize", handleScroll);
      for (const target of eventTargets) {
        target.removeEventListener("wheel", handleWheel);
        target.removeEventListener("touchstart", handleTouchStart);
        target.removeEventListener("touchmove", handleTouchMove);
        target.removeEventListener("touchend", clearTouchTracking);
        target.removeEventListener("touchcancel", clearTouchTracking);
      }
      boundedBody?.removeEventListener("scroll", handleScroll);
      if (contentScrollRegion instanceof HTMLElement) {
        contentScrollRegion.removeEventListener("scroll", handleScroll);
      }
    };
  }, [
    compactHeaderAvailable,
    props.workflowCompactHeader?.forceCompact,
    setWorkflowHeaderMode,
    useBoundedLayout,
  ]);
  useLayoutEffect(() => {
    if (!props.stickyHeaderContent) {
      setStickyHeaderHeight((current) => (current === 0 ? current : 0));
      return;
    }
    const element = stickyHeaderRef.current;
    if (!element) {
      setStickyHeaderHeight((current) => (current === 0 ? current : 0));
      return;
    }
    const updateHeight = () => {
      const nextHeight = Math.round(element.getBoundingClientRect().height);
      setStickyHeaderHeight((current) =>
        current === nextHeight ? current : nextHeight,
      );
    };
    updateHeight();
    const observer = new ResizeObserver(updateHeight);
    observer.observe(element);
    window.addEventListener("resize", updateHeight);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", updateHeight);
    };
  }, [Boolean(props.stickyHeaderContent)]);
  useLayoutEffect(() => {
    if (!props.footerContent) {
      setFooterHeight((current) => (current === 0 ? current : 0));
      return;
    }
    const element = footerRef.current;
    if (!element) {
      setFooterHeight((current) => (current === 0 ? current : 0));
      return;
    }
    const updateHeight = () => {
      const nextHeight = Math.round(element.getBoundingClientRect().height);
      setFooterHeight((current) =>
        current === nextHeight ? current : nextHeight,
      );
    };
    updateHeight();
    const observer = new ResizeObserver(updateHeight);
    observer.observe(element);
    window.addEventListener("resize", updateHeight);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", updateHeight);
    };
  }, [Boolean(props.footerContent)]);
  useLayoutEffect(() => {
    if (props.scrollResetKey == null) {
      return;
    }
    const resetScroll = (element: HTMLElement | null) => {
      if (!element) {
        return;
      }
      element.scrollTop = 0;
      element.scrollLeft = 0;
      element.scrollTo?.({ top: 0, left: 0, behavior: "auto" });
    };
    if (useBoundedLayout) {
      const boundedBody = boundedBodyRef.current;
      resetScroll(boundedBody);
      const contentScrollRegion = boundedBody?.closest(
        ".content-scroll-region",
      );
      resetScroll(
        contentScrollRegion instanceof HTMLElement ? contentScrollRegion : null,
      );
      return;
    }
    const contentScrollRegion = containerRef.current?.closest(
      ".content-scroll-region",
    );
    resetScroll(
      contentScrollRegion instanceof HTMLElement ? contentScrollRegion : null,
    );
  }, [props.scrollResetKey, useBoundedLayout]);
  return (
    <section
      ref={containerRef}
      data-study-app-tab-region="page"
      className={[
        "page-card",
        "page-grid",
        "page-layout-card",
        props.breadcrumbs?.length || props.stickyHeaderContent
          ? "page-layout-card-flush-header"
          : "",
        useBoundedLayout ? "page-layout-shell" : "",
        useBoundedLayout && props.preserveBoundedScrollOnMobile
          ? "page-layout-preserve-mobile-scroll"
          : "",
        props.wide ? "page-card-wide" : "",
        props.narrow ? "page-card-narrow" : "",
        props.drawerInset ? "page-card-drawer-inset" : "",
      ]
        .filter(Boolean)
        .join(" ")}
      style={
        {
          "--page-header-sticky-height": `${stickyHeaderHeight}px`,
          "--page-footer-sticky-height": `${footerHeight}px`,
        } as CSSProperties
      }
    >
      {showHeader && props.stickyHeaderContent ? (
        <div ref={stickyHeaderRef} className="page-header-sticky">
          {showCompactHeader ? (
            compactHeaderNode
          ) : (
            <div data-testid="page-header-expanded">{expandedHeaderNode}</div>
          )}
        </div>
      ) : showHeader ? (
        <div data-testid="page-header-expanded">{expandedHeaderNode}</div>
      ) : null}
      {useBoundedLayout ? (
        <div ref={boundedBodyRef} className="page-layout-body">
          {props.children}
        </div>
      ) : (
        props.children
      )}
      {useBoundedLayout && props.footerContent ? (
        <div ref={footerRef} className="page-layout-footer">
          {props.footerContent}
        </div>
      ) : props.footerContent ? (
        props.footerContent
      ) : null}
    </section>
  );
}

export function FieldLabel(props: { label: string; help?: string }) {
  return (
    <span className="field-label">
      <span>{props.label}</span>
      {props.help ? <HelpTip text={props.help} /> : null}
    </span>
  );
}

export function InlineHelpLabel(props: {
  label: ReactNode;
  help?: string;
  labelClassName?: string;
  helpLabel?: string;
}) {
  return (
    <span className="inline-help">
      <span className={props.labelClassName}>{props.label}</span>
      {props.help ? (
        <HelpTip text={props.help} label={props.helpLabel} />
      ) : null}
    </span>
  );
}

export function ActionButton(props: {
  label: string;
  help?: string;
  buttonRef?: Ref<HTMLButtonElement>;
  onClick?: () => void | Promise<void>;
  disabled?: boolean;
  testId?: string;
  onEngage?: () => void;
  onFocus?: FocusEventHandler<HTMLButtonElement>;
  onKeyDown?: KeyboardEventHandler<HTMLButtonElement>;
  variant?: "ghost" | "outline" | "secondary" | "primary";
  size?: "default" | "dense";
  ariaLabel?: string;
  className?: string;
  helpLabel?: string;
}) {
  const buttonClassName =
    props.variant || props.size || props.className
      ? [
          "action-button",
          props.variant ? `action-button--${props.variant}` : "",
          props.size ? `action-button--${props.size}` : "",
          props.className ?? "",
        ]
          .filter(Boolean)
          .join(" ")
      : props.className;
  return (
    <span className="inline-help">
      <button
        ref={props.buttonRef}
        data-testid={props.testId}
        type="button"
        aria-label={props.ariaLabel}
        className={buttonClassName}
        disabled={props.disabled}
        onFocus={props.onFocus}
        onKeyDown={props.onKeyDown}
        onClick={() => {
          props.onEngage?.();
          void props.onClick?.();
        }}
      >
        {props.label}
      </button>
      {props.help ? (
        <HelpTip
          text={props.help}
          label={props.helpLabel ?? `${props.label} help`}
        />
      ) : null}
    </span>
  );
}

export function LoadingState(props: { label?: string }) {
  return <div className="page-card">Loading {props.label ?? "..."}</div>;
}

export function ErrorState(props: {
  message: string;
  onRetry?: () => unknown;
  retryLabel?: string;
  secondaryAction?: {
    label: string;
    onClick: () => unknown;
    disabled?: boolean;
  };
}) {
  const hasActions = Boolean(props.onRetry || props.secondaryAction);
  return (
    <div className="page-card field-stack">
      <div>{props.message}</div>
      {hasActions ? (
        <div className="button-row">
          {props.onRetry ? (
            <button
              type="button"
              className="ghost-button"
              onClick={() => {
                void props.onRetry?.();
              }}
            >
              {props.retryLabel ?? "Retry"}
            </button>
          ) : null}
          {props.secondaryAction ? (
            <button
              type="button"
              className="ghost-button"
              disabled={props.secondaryAction.disabled}
              onClick={() => {
                void props.secondaryAction?.onClick();
              }}
            >
              {props.secondaryAction.label}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function ValidationSummary(props: {
  feedback?: ValidationFeedback;
  message?: string | null;
}) {
  const message = props.feedback?.message ?? props.message ?? null;
  const items = props.feedback?.items ?? [];
  if (!message && !items.length) {
    return null;
  }
  return (
    <div className="validation-summary">
      {items.length ? (
        <ul>
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : (
        <div>{message}</div>
      )}
    </div>
  );
}

export function CompactInfoCard(props: {
  title: string;
  rows: CompactInfoRow[];
  variant?: "default" | "dense";
  className?: string;
}) {
  return (
    <div
      className={[
        "page-card",
        "field-stack",
        "compact-info-card",
        props.variant === "dense" ? "compact-info-card-dense" : "",
        props.className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <h3>{props.title}</h3>
      <dl className="compact-info-grid">
        {props.rows.map((row, index) => (
          <div key={`${props.title}-${index}`} className="compact-info-row">
            <dt>
              <InlineHelpLabel
                label={row.label}
                help={row.help}
                helpLabel={
                  typeof row.label === "string"
                    ? `${props.title} ${row.label} help`
                    : `${props.title} field help`
                }
              />
            </dt>
            <dd>{row.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
