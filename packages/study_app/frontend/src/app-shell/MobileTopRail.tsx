import { type ReactNode, useEffect, useState } from "react";

import { Link } from "@tanstack/react-router";

import { CompactRailPopover } from "../components/CompactRailPopover";
import { LockClosedIcon, MoonIcon, NavigationMenuIcon, SignOutIcon, SunIcon } from "../components/Icons";
import { StudyBrandLockup } from "../components/StudyBrand";
import { CompactInfoCard } from "../components/common/PageScaffold";
import type { SidebarNavItem } from "../pageMetadata";
import type { CompactInfoRow } from "../pageUtils";
import type { CompactRailPanels } from "../sidebarShellContext";
import { useConnectivity } from "../connectivityContext";
import type { ConnectivityQualityState } from "../hooks/useConnectivityQuality";
import type { HistoryState, ParsedHistoryState } from "@tanstack/history";
import type { NonNullableUpdater } from "@tanstack/router-core";

type ThemeMode = "dark" | "light";

const CLOSED_MENU_STATE = {
  open: false,
  pinned: false,
};

function connectivityClassName(quality: ConnectivityQualityState["quality"]) {
  if (quality === "unknown") {
    return "is-unknown is-checking";
  }
  return `is-${quality.replace(/_/g, "-")}`;
}

export function MobileTopRail(props: {
  brandTitle: string;
  brandTo: "/" | "/admin";
  identityRows: CompactInfoRow[];
  navigationItems: SidebarNavItem[];
  onChangePassword: () => void;
  onSignOut: () => void;
  onToggleTheme: () => void;
  pathname: string;
  theme: ThemeMode;
  tutorialEntryState?: NonNullableUpdater<ParsedHistoryState, HistoryState>;
  workflowPanels: CompactRailPanels;
}) {
  const connectivity = useConnectivity();
  const [menuState, setMenuState] = useState(CLOSED_MENU_STATE);

  useEffect(() => {
    setMenuState(CLOSED_MENU_STATE);
  }, [props.pathname]);

  const closeMenu = () => setMenuState(CLOSED_MENU_STATE);
  const menuSections: ReactNode[] = [];

  if (props.navigationItems.length) {
    menuSections.push(
      <section key="navigation" className="mobile-top-rail-menu-section">
        <div className="compact-rail-popover-heading">
          <strong>Navigation</strong>
        </div>
        <div className="compact-rail-popover-links">
          {props.navigationItems.map((item) => {
            const isParentActive = item.matches(props.pathname);
            return (
              <div key={item.id} className="nav-group">
                <Link
                  to={item.to}
                  state={
                    item.to === "/tutorial" || item.to.startsWith("/tutorial/")
                      ? props.tutorialEntryState
                      : undefined
                  }
                  className={`nav-link nav-link-parent${isParentActive ? " nav-link-active" : ""}`}
                  aria-current={isParentActive && !item.children?.length ? "page" : undefined}
                  onClick={closeMenu}
                >
                  {item.label}
                </Link>
                {item.children?.length ? (
                  <div className="nav-children" role="group" aria-label={`${item.label} navigation`}>
                    {item.children.map((child) => {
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
                            closeMenu();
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
                          onClick={closeMenu}
                        >
                          {child.label}
                        </Link>
                      );
                    })}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </section>,
    );
  }

  if (props.workflowPanels.caseInfo || props.workflowPanels.timer) {
    menuSections.push(
      <section key="workflow" className="mobile-top-rail-menu-section">
        <div className="compact-rail-popover-heading">
          <strong>Workspace</strong>
        </div>
        <div className="mobile-top-rail-menu-panels">
          {props.workflowPanels.caseInfo}
          {props.workflowPanels.timer}
        </div>
      </section>,
    );
  }

  menuSections.push(
    <section key="account" className="mobile-top-rail-menu-section">
      <CompactInfoCard
        title="User Identity"
        variant="dense"
        rows={props.identityRows}
        className="mobile-top-rail-account-card"
      />
    </section>,
  );

  menuSections.push(
    <section key="actions" className="mobile-top-rail-menu-section">
      <div className="compact-rail-popover-heading">
        <strong>Actions</strong>
      </div>
      <div className="mobile-top-rail-action-list">
        <button
          type="button"
          className="nav-link nav-button"
          onClick={() => {
            closeMenu();
            props.onToggleTheme();
          }}
        >
          <span className="mobile-top-rail-action-icon" aria-hidden="true">
            {props.theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </span>
          {props.theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
        </button>
        <button
          type="button"
          className="nav-link nav-button"
          onClick={() => {
            closeMenu();
            props.onChangePassword();
          }}
        >
          <span className="mobile-top-rail-action-icon" aria-hidden="true">
            <LockClosedIcon />
          </span>
          Reset password
        </button>
        <button
          type="button"
          className="nav-link nav-button"
          onClick={() => {
            closeMenu();
            props.onSignOut();
          }}
        >
          <span className="mobile-top-rail-action-icon" aria-hidden="true">
            <SignOutIcon />
          </span>
          Sign out
        </button>
      </div>
    </section>,
  );

  return (
    <header className="mobile-top-rail" data-testid="mobile-top-rail">
      <div className="mobile-top-rail-slot mobile-top-rail-slot-start">
        <Link
          to={props.brandTo}
          className="mobile-top-rail-brand"
          title={props.brandTitle}
          aria-label="ChatEHR Pre-op"
        >
          <StudyBrandLockup variant="sidebar" className="mobile-top-rail-brand-lockup" />
        </Link>
      </div>
      <div className="mobile-top-rail-slot mobile-top-rail-slot-center">
        <CompactRailPopover
          label="Open navigation menu"
          icon={<NavigationMenuIcon />}
          testId="mobile-top-rail-navigation"
          isOpen={menuState.open}
          isPinned={menuState.open && menuState.pinned}
          openPreview={() => setMenuState({ open: true, pinned: false })}
          pin={() =>
            setMenuState((current) =>
              current.open && current.pinned ? CLOSED_MENU_STATE : { open: true, pinned: true },
            )
          }
          close={closeMenu}
          placement="bottom-center"
          triggerClassName="mobile-top-rail-menu-button"
          popoverClassName="mobile-top-rail-menu"
        >
          <div className="mobile-top-rail-menu-stack">{menuSections}</div>
        </CompactRailPopover>
      </div>
      <div className="mobile-top-rail-slot mobile-top-rail-slot-end">
        <div
          className={`status-chip mobile-top-rail-connectivity-chip ${connectivityClassName(connectivity.quality)}`}
          title={connectivity.description}
          aria-label={`Connectivity status: ${connectivity.label}. ${connectivity.description}`}
        >
          {connectivity.label}
        </div>
      </div>
    </header>
  );
}
