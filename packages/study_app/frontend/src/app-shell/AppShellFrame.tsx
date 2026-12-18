import {
  type CSSProperties,
  type Dispatch,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type SetStateAction,
} from "react";

import { Link } from "@tanstack/react-router";

import { CompactSidebarRail } from "../components/CompactSidebarRail";
import { ChevronLeftIcon, MoonIcon, SunIcon } from "../components/Icons";
import { StudyBrandLockup } from "../components/StudyBrand";
import { CompactInfoCard } from "../components/common/PageScaffold";
import { AppViewModeNavigationContext } from "../appViewModeContext";
import { NavigationHistoryProvider } from "../navigationHistory";
import type { SidebarNavItem } from "../pageMetadata";
import { formatDateTimeLabelWithOptions, type CompactInfoRow } from "../pageUtils";
import { ThemeModeContext, type ThemeMode } from "../themeMode";
import { SidebarShellContext, type CompactRailPanels } from "../sidebarShellContext";
import { getCompactRailWidth, getSidebarWidthBounds, type SidebarDisplayMode } from "../sidebarLayout";
import { OfflineBanner } from "../components/OfflineBanner";
import { MobileTopRail } from "./MobileTopRail";
import type { ConnectivityQualityState } from "../hooks/useConnectivityQuality";
import { useConnectivity } from "../connectivityContext";

function connectivityClassName(quality: ConnectivityQualityState["quality"]) {
  if (quality === "unknown") {
    return "is-unknown is-checking";
  }
  return `is-${quality.replace(/_/g, "-")}`;
}

export function AppShellFrame(props: {
  authData: {
    study_clock_active?: boolean;
    study_clock_available?: boolean;
    study_clock_effective_now_utc?: string | null;
    study_timezone?: string | null;
  } | null;
  blockedByPasswordReset: boolean;
  brandDashboardPath: "/" | "/admin";
  brandDashboardTitle: string;
  children: ReactNode;
  clearPendingModeSwitch: () => void;
  compactRailAvailable: boolean;
  compactRailPanels: CompactRailPanels;
  effectiveSidebarDisplayMode: SidebarDisplayMode;
  hasAdminAccess: boolean;
  identityRows: CompactInfoRow[];
  isAuthenticated: boolean;
  isAuthShellRoute: boolean;
  mobileShellActive: boolean;
  navigationItems: SidebarNavItem[];
  onSetCompactRailPanels: (panels: CompactRailPanels) => void;
  onOpenChangePassword: () => void;
  onSidebarDisplayModeChange: (mode: SidebarDisplayMode) => void;
  onSignOut: () => void;
  onStartSidebarResize: (event: ReactPointerEvent<HTMLDivElement>) => void;
  pathname: string;
  restrictedSession: boolean;
  sidebarShellStyle: CSSProperties;
  sidebarWidth: number;
  theme: ThemeMode;
  toggleTheme: () => void;
  tutorialState?: unknown;
  setTheme: Dispatch<SetStateAction<ThemeMode>>;
}) {
  const connectivity = useConnectivity();
  const shellMode = props.mobileShellActive ? "compact" : props.effectiveSidebarDisplayMode;
  const effectiveStudyTimeLabel = props.authData?.study_clock_effective_now_utc
    ? formatDateTimeLabelWithOptions(props.authData.study_clock_effective_now_utc, {
        includeTimeZone: true,
        timeZone: props.authData.study_timezone ?? undefined,
      })
    : null;
  const content = (
    <main className={`content${props.mobileShellActive ? " content-mobile" : ""}`}>
      {props.authData?.study_clock_active ? (
        <div className="study-clock-banner" data-testid="study-clock-banner">
          <div className="study-clock-banner-copy">
            <strong>Simulated study time active</strong>
            <span>
              {effectiveStudyTimeLabel
                ? `Effective study time: ${effectiveStudyTimeLabel}`
                : "Study-facing dates and deadlines may differ from wall time."}
            </span>
          </div>
          {props.hasAdminAccess ? <Link to="/admin/study-clock">Open Study Clock</Link> : null}
        </div>
      ) : null}
      <div className="content-scroll-region">
        {props.blockedByPasswordReset ? (
          <CompactInfoCard
            title="Password Change Required"
            rows={[
              {
                label: "Next step",
                value: "Update your password to continue using the study app.",
              },
              {
                label: "Access",
                value: "Other pages stay unavailable until the password change succeeds.",
              },
            ]}
          />
        ) : (
          props.children
        )}
      </div>
    </main>
  );
  const chrome = props.mobileShellActive ? (
    <MobileTopRail
      brandTitle={props.brandDashboardTitle}
      brandTo={props.brandDashboardPath}
      identityRows={props.identityRows}
      navigationItems={!props.restrictedSession ? props.navigationItems : []}
      onChangePassword={props.onOpenChangePassword}
      onSignOut={props.onSignOut}
      onToggleTheme={props.toggleTheme}
      pathname={props.pathname}
      theme={props.theme}
      tutorialEntryState={props.tutorialState as never}
      workflowPanels={props.compactRailPanels}
    />
  ) : props.effectiveSidebarDisplayMode === "compact" ? (
    <CompactSidebarRail
      brandTo={props.brandDashboardPath}
      identityRows={props.identityRows}
      navigationItems={!props.restrictedSession ? props.navigationItems : []}
      onChangePassword={props.onOpenChangePassword}
      onExpand={() => props.onSidebarDisplayModeChange("full")}
      onSignOut={props.onSignOut}
      onToggleTheme={props.toggleTheme}
      pathname={props.pathname}
      theme={props.theme}
      tutorialEntryState={props.tutorialState as never}
      workflowPanels={props.compactRailPanels}
    />
  ) : (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <Link
          to={props.brandDashboardPath}
          className="sidebar-brand-link"
          title={props.brandDashboardTitle}
        >
          <StudyBrandLockup variant="sidebar" />
        </Link>
        <div className="sidebar-brand-controls">
          <div
            className={`status-chip sidebar-connectivity-chip ${connectivityClassName(connectivity.quality)}`}
            title={connectivity.description}
            aria-label={`Connectivity status: ${connectivity.label}. ${connectivity.description}`}
          >
            {connectivity.label}
          </div>
          {props.isAuthenticated && props.compactRailAvailable ? (
            <button
              type="button"
              className="icon-button sidebar-collapse-button"
              aria-label="Collapse sidebar"
              data-testid="sidebar-collapse-button"
              onClick={() => props.onSidebarDisplayModeChange("compact")}
            >
              <ChevronLeftIcon />
            </button>
          ) : null}
        </div>
      </div>
      {props.isAuthenticated ? (
        <CompactInfoCard
          title="User Identity"
          variant="dense"
          rows={props.identityRows}
          className="sidebar-identity-card"
        />
      ) : null}
      {props.isAuthenticated ? (
        <div id="sidebar-context-panels" className="sidebar-context-panels" />
      ) : null}
      {props.isAuthenticated ? <div className="sidebar-section-label">Navigation</div> : null}
      <nav className="sidebar-nav">
        {props.isAuthenticated && !props.restrictedSession ? (
          <>
            {props.navigationItems.map((item) => {
              const isParentActive = item.matches(props.pathname);
              const activeChild =
                item.children?.find((child) => child.matches(props.pathname)) ?? null;
              return (
                <div key={item.id} className="nav-group">
                  <div className={`nav-parent-row${isParentActive ? " nav-parent-row-active" : ""}`}>
                    <Link
                      to={item.to}
                      state={
                        item.to === "/tutorial" || item.to.startsWith("/tutorial/")
                          ? (props.tutorialState as never)
                          : undefined
                      }
                      className={`nav-link nav-link-parent${isParentActive ? " nav-link-active" : ""}`}
                      title={item.title}
                      aria-current={isParentActive && activeChild === null ? "page" : undefined}
                    >
                      {item.label}
                    </Link>
                  </div>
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
                            title={child.title}
                            aria-current={isChildActive ? "page" : undefined}
                            aria-disabled={child.disabled ? "true" : undefined}
                            onClick={child.onSelect}
                          >
                            {child.label}
                          </button>
                        ) : (
                          <Link
                            key={child.id}
                            to={child.to}
                            state={
                              child.to === "/tutorial" || child.to.startsWith("/tutorial/")
                                ? (props.tutorialState as never)
                                : undefined
                            }
                            className={className}
                            title={child.title}
                            aria-current={isChildActive ? "page" : undefined}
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
          </>
        ) : null}
      </nav>
      <div className="sidebar-controls">
        <label className="theme-switch" title="Toggle between dark and light mode.">
          <input
            type="checkbox"
            checked={props.theme === "dark"}
            onChange={(event) => props.setTheme(event.target.checked ? "dark" : "light")}
          />
          <span className="theme-switch-track" aria-hidden="true">
            <span className="theme-switch-icon theme-switch-icon-left">
              <SunIcon />
            </span>
            <span className="theme-switch-icon theme-switch-icon-right">
              <MoonIcon />
            </span>
            <span className="theme-switch-thumb">
              {props.theme === "dark" ? <MoonIcon /> : <SunIcon />}
            </span>
          </span>
          <span>{props.theme === "dark" ? "Dark mode" : "Light mode"}</span>
        </label>
        {props.isAuthenticated ? (
          <button
            type="button"
            className="nav-link nav-button"
            onClick={props.onOpenChangePassword}
            title="Open the current-password change form."
          >
            Reset password
          </button>
        ) : null}
        {props.isAuthenticated ? (
          <button
            type="button"
            className="nav-link nav-button"
            onClick={props.onSignOut}
            title="Sign out of the current study-app session."
          >
            Sign out
          </button>
        ) : null}
      </div>
    </aside>
  );

  return (
    <>
      <OfflineBanner />
      <ThemeModeContext.Provider
        value={{
          theme: props.theme,
          setTheme: props.setTheme,
          toggleTheme: props.toggleTheme,
        }}
      >
        <AppViewModeNavigationContext.Provider
          value={{
            clearPendingModeSwitch: props.clearPendingModeSwitch,
          }}
        >
          <NavigationHistoryProvider>
            {props.isAuthShellRoute ? (
              <main className="content" data-testid="auth-shell">
                <div className="content-scroll-region">{props.children}</div>
              </main>
            ) : (
              <SidebarShellContext.Provider
                value={{
                  mode: shellMode,
                  setMode: props.onSidebarDisplayModeChange,
                  compactRailPanels: props.compactRailPanels,
                  setCompactRailPanels: props.onSetCompactRailPanels,
                  compactRailAvailable: props.compactRailAvailable,
                }}
              >
                <div
                  className={`app-shell${props.effectiveSidebarDisplayMode === "compact" ? " app-shell-compact" : ""}${props.mobileShellActive ? " app-shell-mobile" : ""}`}
                  style={props.sidebarShellStyle}
                >
                  <div className="app-shell-chrome-slot">{chrome}</div>
                  <div className="app-shell-resize-slot">
                    {!props.mobileShellActive && props.isAuthenticated && props.compactRailAvailable ? (
                      <div
                        className="sidebar-resize-handle"
                        data-testid="sidebar-resize-handle"
                        role="separator"
                        aria-label="Resize left sidebar"
                        aria-orientation="vertical"
                        aria-valuemin={getCompactRailWidth()}
                        aria-valuemax={getSidebarWidthBounds().max}
                        aria-valuenow={Math.round(
                          props.effectiveSidebarDisplayMode === "compact"
                            ? getCompactRailWidth()
                            : props.sidebarWidth,
                        )}
                        onPointerDown={props.onStartSidebarResize}
                      />
                    ) : null}
                  </div>
                  {content}
                </div>
              </SidebarShellContext.Provider>
            )}
          </NavigationHistoryProvider>
        </AppViewModeNavigationContext.Provider>
      </ThemeModeContext.Provider>
    </>
  );
}
