import { useCallback, useEffect, useState } from "react";

import { Link } from "@tanstack/react-router";

import {
  CaseInfoIcon,
  ChevronRightIcon,
  ClockIcon,
  LockClosedIcon,
  MoonIcon,
  NavigationMenuIcon,
  SignOutIcon,
  SunIcon,
  UserCircleIcon,
} from "./Icons";
import { StudyBrandMark } from "./StudyBrand";
import { CompactRailPopover } from "./CompactRailPopover";
import { CompactInfoCard } from "./common/PageScaffold";
import type { CompactInfoRow } from "../pageUtils";
import type { SidebarNavItem } from "../pageMetadata";
import type { CompactRailPanels } from "../sidebarShellContext";
import { useConnectivity } from "../connectivityContext";
import type { ConnectivityQualityState } from "../hooks/useConnectivityQuality";
import type { HistoryState, ParsedHistoryState } from "@tanstack/history";
import type { NonNullableUpdater } from "@tanstack/router-core";

type ThemeMode = "dark" | "light";
export type RailPopoverId = "navigation" | "case-info" | "timer" | "account";
export type RailPopoverState = {
  id: RailPopoverId | null;
  pinned: boolean;
};

const CLOSED_POPOVER_STATE: RailPopoverState = {
  id: null,
  pinned: false,
};

function connectivityClassName(quality: ConnectivityQualityState["quality"]) {
  if (quality === "unknown") {
    return "is-unknown is-checking";
  }
  return `is-${quality.replace(/_/g, "-")}`;
}

export function CompactSidebarRail(props: {
  brandTo: "/" | "/admin";
  navigationItems: SidebarNavItem[];
  pathname: string;
  tutorialEntryState?: NonNullableUpdater<ParsedHistoryState, HistoryState>;
  identityRows: CompactInfoRow[];
  theme: ThemeMode;
  onToggleTheme: () => void;
  onChangePassword: () => void;
  onSignOut: () => void;
  onExpand: () => void;
  workflowPanels: CompactRailPanels;
}) {
  const connectivity = useConnectivity();
  const [popoverState, setPopoverState] = useState<RailPopoverState>(CLOSED_POPOVER_STATE);
  const brandTitle = props.brandTo === "/admin" ? "Open Admin Dashboard" : "Open Task Dashboard";
  const availablePopoverIds = new Set<RailPopoverId>(["account"]);
  if (props.navigationItems.length) {
    availablePopoverIds.add("navigation");
  }
  if (props.workflowPanels.caseInfo) {
    availablePopoverIds.add("case-info");
  }
  if (props.workflowPanels.timer) {
    availablePopoverIds.add("timer");
  }

  const closePopover = useCallback(() => {
    setPopoverState(CLOSED_POPOVER_STATE);
  }, []);
  const openPopoverPreview = useCallback((id: RailPopoverId) => {
    setPopoverState({ id, pinned: false });
  }, []);
  const pinPopover = useCallback((id: RailPopoverId) => {
    setPopoverState((current) =>
      current.id === id && current.pinned ? CLOSED_POPOVER_STATE : { id, pinned: true },
    );
  }, []);
  const closePopoverIfActive = useCallback((id: RailPopoverId) => {
    setPopoverState((current) => (current.id === id ? CLOSED_POPOVER_STATE : current));
  }, []);

  useEffect(() => {
    if (popoverState.id && !availablePopoverIds.has(popoverState.id)) {
      setPopoverState(CLOSED_POPOVER_STATE);
    }
  }, [
    popoverState.id,
    props.navigationItems.length,
    props.workflowPanels.caseInfo,
    props.workflowPanels.timer,
  ]);

  useEffect(() => {
    setPopoverState(CLOSED_POPOVER_STATE);
  }, [props.pathname]);

  return (
    <aside className="compact-rail" aria-label="Compact sidebar">
      <div className="compact-rail-top">
        <Link to={props.brandTo} className="compact-rail-brand" title={brandTitle}>
          <StudyBrandMark className="compact-rail-brand-mark" alt="ChatEHR Pre-op" />
        </Link>
        <span
          className={`compact-rail-connectivity ${connectivityClassName(connectivity.quality)}`}
          title={connectivity.description}
          aria-label={`Connectivity status: ${connectivity.label}. ${connectivity.description}`}
        />
        <button
          type="button"
          className="icon-button compact-rail-icon-button"
          aria-label="Expand sidebar"
          data-testid="compact-rail-expand-button"
          onClick={props.onExpand}
        >
          <ChevronRightIcon />
        </button>
      </div>

      <div className="compact-rail-middle">
        <CompactRailPopover
          label="Account details"
          icon={<UserCircleIcon />}
          testId="compact-rail-account"
          isOpen={popoverState.id === "account"}
          isPinned={popoverState.id === "account" && popoverState.pinned}
          openPreview={() => openPopoverPreview("account")}
          pin={() => pinPopover("account")}
          close={() => closePopoverIfActive("account")}
        >
          <CompactInfoCard
            title="User Identity"
            variant="dense"
            rows={props.identityRows}
            className="compact-rail-account-card"
          />
        </CompactRailPopover>

        {props.workflowPanels.caseInfo ? (
          <CompactRailPopover
            label="Case info"
            icon={<CaseInfoIcon />}
            testId="compact-rail-case-info"
            isOpen={popoverState.id === "case-info"}
            isPinned={popoverState.id === "case-info" && popoverState.pinned}
            openPreview={() => openPopoverPreview("case-info")}
            pin={() => pinPopover("case-info")}
            close={() => closePopoverIfActive("case-info")}
          >
            {props.workflowPanels.caseInfo}
          </CompactRailPopover>
        ) : null}

        {props.workflowPanels.timer ? (
          <CompactRailPopover
            label="Timer"
            icon={<ClockIcon />}
            testId="compact-rail-timer"
            isOpen={popoverState.id === "timer"}
            isPinned={popoverState.id === "timer" && popoverState.pinned}
            openPreview={() => openPopoverPreview("timer")}
            pin={() => pinPopover("timer")}
            close={() => closePopoverIfActive("timer")}
          >
            {props.workflowPanels.timer}
          </CompactRailPopover>
        ) : null}

        {props.navigationItems.length ? (
          <CompactRailPopover
            label="Navigation"
            icon={<NavigationMenuIcon />}
            testId="compact-rail-navigation"
            isOpen={popoverState.id === "navigation"}
            isPinned={popoverState.id === "navigation" && popoverState.pinned}
            openPreview={() => openPopoverPreview("navigation")}
            pin={() => pinPopover("navigation")}
            close={() => closePopoverIfActive("navigation")}
          >
            <div className="compact-rail-popover-stack">
              {props.navigationItems.map((item) => {
                const isParentActive = item.matches(props.pathname);
                return (
                  <div key={item.id} className="compact-rail-popover-section">
                    <div className="compact-rail-popover-heading">
                      <strong>{item.label}</strong>
                    </div>
                    <div className="compact-rail-popover-links">
                      <Link
                        to={item.to}
                        state={
                          item.to === "/tutorial" || item.to.startsWith("/tutorial/")
                            ? props.tutorialEntryState
                            : undefined
                        }
                        className={`nav-link nav-link-parent${isParentActive ? " nav-link-active" : ""}`}
                        aria-current={isParentActive && !item.children?.length ? "page" : undefined}
                        onClick={closePopover}
                      >
                        {item.label}
                      </Link>
                      {item.children?.map((child) => {
                        const isChildActive = child.matches(props.pathname);
                        const className = `nav-link nav-link-child nav-link-buttonlike${
                          isChildActive ? " nav-link-active" : ""
                        }${child.disabled ? " nav-link-disabled" : ""}`;
                        return child.onSelect ? (
                          <button
                            key={child.id}
                            type="button"
                            className={className}
                            aria-current={isChildActive ? "page" : undefined}
                            aria-disabled={child.disabled ? "true" : undefined}
                            onClick={() => {
                              closePopover();
                              child.onSelect?.();
                            }}
                          >
                            {child.label}
                          </button>
                        ) : (
                          <Link
                            key={child.id}
                            to={child.to}
                            state={
                              child.to === "/tutorial" || child.to.startsWith("/tutorial/")
                                ? props.tutorialEntryState
                                : undefined
                            }
                            className={className}
                            aria-current={isChildActive ? "page" : undefined}
                            onClick={closePopover}
                          >
                            {child.label}
                          </Link>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </CompactRailPopover>
        ) : null}
      </div>

      <div className="compact-rail-bottom">
        <button
          type="button"
          className="icon-button compact-rail-icon-button"
          aria-label={props.theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          data-testid="compact-rail-theme-button"
          onClick={props.onToggleTheme}
        >
          {props.theme === "dark" ? <SunIcon /> : <MoonIcon />}
        </button>
        <button
          type="button"
          className="icon-button compact-rail-icon-button"
          aria-label="Reset password"
          data-testid="compact-rail-change-password"
          onClick={props.onChangePassword}
        >
          <LockClosedIcon />
        </button>
        <button
          type="button"
          className="icon-button compact-rail-icon-button"
          aria-label="Sign out"
          data-testid="compact-rail-sign-out"
          onClick={props.onSignOut}
        >
          <SignOutIcon />
        </button>
      </div>
    </aside>
  );
}
