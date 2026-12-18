import { type CSSProperties, useContext, useEffect, useMemo, useState } from "react";

import { QueryObserver } from "@tanstack/query-core";
import { QueryClientContext } from "@tanstack/react-query";
import { Outlet, useLocation, useNavigate } from "@tanstack/react-router";

import { Modal } from "../components/common/Modal";
import { ToastProvider } from "../components/common/ToastProvider";
import { FieldLabel } from "../components/common/PageScaffold";
import { ConnectivityProvider } from "../connectivityContext";
import { queryKeys } from "../api/queryKeys";
import {
  getNewCaseContext,
  intakeGateStateFromStatus,
  type IntakeGateState,
  type NewCaseContextResponse,
} from "../api/workflows";
import { useLogout, useRequireAuth, useUpdateMyPreferences } from "../hooks/useSession";
import { navigationItemsForUser } from "../pageMetadata";
import {
  detectBrowserTimeZone,
  listSupportedTimeZones,
  resolveAdminDisplayTimeZone,
  setAdminDateTimeDisplayContext,
} from "../pageUtils";
import { ChangePasswordForm } from "../pages/auth/ChangePasswordForm";
import { getCompactRailWidth } from "../sidebarLayout";
import { AppShellAuthContext } from "./authContext";
import { AppShellFrame } from "./AppShellFrame";
import { useAppShellSession } from "./useAppShellSession";
import { useSidebarState } from "./useSidebarState";
import { useThemeState } from "./useThemeState";

export function AppShell() {
  const navigate = useNavigate();
  const location = useLocation();
  const auth = useRequireAuth();
  const logoutMutation = useLogout();
  const updateMyPreferencesMutation = useUpdateMyPreferences();
  const queryClient = useContext(QueryClientContext);
  const [isChangePasswordOpen, setIsChangePasswordOpen] = useState(false);
  const [isAdminDisplayTimezoneOpen, setIsAdminDisplayTimezoneOpen] = useState(false);
  const [shellIntakeGate, setShellIntakeGate] = useState<IntakeGateState | null>(null);
  const [isShellIntakeGateModalOpen, setIsShellIntakeGateModalOpen] = useState(false);
  const [useBrowserDisplayTimezone, setUseBrowserDisplayTimezone] = useState(true);
  const [timezoneDraft, setTimezoneDraft] = useState("");
  const [timezoneError, setTimezoneError] = useState<string | null>(null);
  const session = useAppShellSession({
    auth,
    location,
    navigate,
  });
  const themeState = useThemeState();
  const sidebarState = useSidebarState({
    authResolved: !auth.isLoading,
    isAuthenticated: session.isAuthenticated,
    workspaceShellActive: session.workspaceShellActive,
  });

  const brandDashboardPath: "/" | "/admin" =
    session.currentRouteOwner === "admin" ? "/admin" : "/";
  const brandDashboardTitle =
    brandDashboardPath === "/admin" ? "Open Admin Dashboard" : "Open Task Dashboard";
  const sidebarShellStyle = {
    "--sidebar-width": `${sidebarState.sidebarWidth}px`,
    "--compact-rail-width": `${getCompactRailWidth()}px`,
  } as CSSProperties;
  const roleControlModes: Array<"rater" | "admin"> = [];
  if (session.hasRaterAccess) {
    roleControlModes.push("rater");
  }
  if (session.hasAdminAccess) {
    roleControlModes.push("admin");
  }
  const browserTimeZone = detectBrowserTimeZone();
  const effectiveAdminDisplayTimeZone = resolveAdminDisplayTimeZone(
    session.authData?.display_timezone,
  );
  const adminDisplayTimeZoneLabel = effectiveAdminDisplayTimeZone;
  const timeZoneOptions = listSupportedTimeZones();

  useEffect(() => {
    setAdminDateTimeDisplayContext({
      enabled: session.currentRouteOwner === "admin" && session.hasAdminAccess,
      timeZone: session.authData?.display_timezone,
    });
    return () => {
      setAdminDateTimeDisplayContext({
        enabled: false,
        timeZone: null,
      });
    };
  }, [session.authData?.display_timezone, session.currentRouteOwner, session.hasAdminAccess]);

  useEffect(() => {
    if (!isAdminDisplayTimezoneOpen) {
      return;
    }
    setUseBrowserDisplayTimezone(!session.authData?.display_timezone);
    setTimezoneDraft(session.authData?.display_timezone ?? effectiveAdminDisplayTimeZone);
    setTimezoneError(null);
  }, [
    effectiveAdminDisplayTimeZone,
    isAdminDisplayTimezoneOpen,
    session.authData?.display_timezone,
  ]);

  useEffect(() => {
    const applyContext = (context: NewCaseContextResponse) => {
      const nextGate = intakeGateStateFromStatus(context.anes_a_intake);
      setShellIntakeGate(nextGate);
      if (!nextGate) {
        setIsShellIntakeGateModalOpen(false);
      }
    };
    const clearContext = () => {
      setShellIntakeGate(null);
      setIsShellIntakeGateModalOpen(false);
    };
    if (!session.isAuthenticated || !session.hasRaterAccess || session.restrictedSession) {
      clearContext();
      return undefined;
    }
    if (!queryClient) {
      let isCurrent = true;
      void getNewCaseContext(browserTimeZone)
        .then((context) => {
          if (!isCurrent) {
            return;
          }
          applyContext(context);
        })
        .catch(() => {
          if (!isCurrent) {
            return;
          }
          clearContext();
        });
      return () => {
        isCurrent = false;
      };
    }

    const queryKey = queryKeys.auth.newCaseContext(browserTimeZone);
    const cachedContext = queryClient.getQueryData<NewCaseContextResponse>(queryKey);
    if (cachedContext) {
      applyContext(cachedContext);
    }

    const observer = new QueryObserver(queryClient, {
      queryKey,
      queryFn: () => getNewCaseContext(browserTimeZone),
    });
    const unsubscribe = observer.subscribe((result) => {
      if (result.data) {
        applyContext(result.data);
        return;
      }
      if (result.error) {
        clearContext();
      }
    });
    void observer.refetch().catch(() => {
      clearContext();
    });
    return () => {
      unsubscribe();
      observer.destroy();
    };
  }, [
    browserTimeZone,
    location.pathname,
    queryClient,
    session.hasRaterAccess,
    session.isAuthenticated,
    session.restrictedSession,
  ]);

  const navigationItems = useMemo(() => {
    const baseItems = navigationItemsForUser({
      hasAdminAccess: session.hasAdminAccess,
      hasRaterAccess: session.hasRaterAccess,
      appViewMode: session.restrictedSession ? null : session.activeAppViewMode,
      studyClockAvailable: session.authData?.study_clock_available,
    });
    if (!shellIntakeGate) {
      return baseItems;
    }
    return baseItems.map((item) => ({
      ...item,
      children: item.children?.map((child) =>
        child.id === "new-case"
          ? {
              ...child,
              disabled: true,
              title: shellIntakeGate.detail,
              onSelect: () => setIsShellIntakeGateModalOpen(true),
            }
          : child,
      ),
    }));
  }, [
    session.activeAppViewMode,
    session.authData?.study_clock_available,
    session.hasAdminAccess,
    session.hasRaterAccess,
    session.restrictedSession,
    shellIntakeGate,
  ]);

  const identityRows = [
    {
      label: "Name",
      value: session.authData?.display_name?.trim() || session.authData?.username || "—",
    },
    {
      label: "Username",
      value: session.authData?.username || "—",
    },
    ...(session.hasAdminAccess
      ? [
          {
            label: (
              <span className="sidebar-identity-label-inline-action">
                <span>Admin time</span>
                <button
                  type="button"
                  className="icon-button sidebar-identity-action-button sidebar-identity-action-button-inline"
                  aria-label="Edit admin time display timezone"
                  title="Edit admin time display timezone"
                  onClick={() => setIsAdminDisplayTimezoneOpen(true)}
                >
                  <span className="sidebar-identity-action-glyph" aria-hidden="true">
                    ✎
                  </span>
                </button>
              </span>
            ),
            help: "Affects admin-facing time display only.",
            value: adminDisplayTimeZoneLabel,
          },
        ]
      : []),
    ...(session.hasAdminAccess && !session.restrictedSession
      ? [
          {
            label: "Roles",
            value: (
              <div className="segmented-control" aria-label="Available roles">
                {roleControlModes.map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    className={`segmented-control__item${session.activeAppViewMode === mode ? " is-active" : ""}`}
                    aria-pressed={session.activeAppViewMode === mode}
                    onClick={() => session.requestAppViewMode(mode)}
                  >
                    {mode === "rater" ? "Rater" : "Admin"}
                  </button>
                ))}
              </div>
            ),
          },
        ]
      : []),
  ];

  const handleSignOut = () =>
    void logoutMutation.mutateAsync().then(async () => {
      await navigate({ to: "/login", replace: true });
    });
  const handleOpenChangePassword = () => setIsChangePasswordOpen(true);
  const handleSaveAdminDisplayTimezone = async () => {
    const trimmedTimezone = timezoneDraft.trim();
    if (!useBrowserDisplayTimezone && !trimmedTimezone) {
      setTimezoneError("Select an IANA timezone or switch back to browser-local display.");
      return;
    }
    setTimezoneError(null);
    try {
      await updateMyPreferencesMutation.mutateAsync({
        display_timezone: useBrowserDisplayTimezone ? null : trimmedTimezone,
      });
      setIsAdminDisplayTimezoneOpen(false);
    } catch (error) {
      setTimezoneError(error instanceof Error ? error.message : "Unable to update admin display timezone.");
    }
  };

  return (
    <AppShellAuthContext.Provider value={auth}>
      <ToastProvider>
        <ConnectivityProvider options={{ enabled: session.isAuthenticated }}>
          <AppShellFrame
            authData={session.authData ?? null}
            blockedByPasswordReset={session.blockedByPasswordReset}
            brandDashboardPath={brandDashboardPath}
            brandDashboardTitle={brandDashboardTitle}
            clearPendingModeSwitch={session.clearPendingModeSwitch}
            compactRailAvailable={sidebarState.compactRailAvailable}
            compactRailPanels={sidebarState.compactRailPanels}
            effectiveSidebarDisplayMode={sidebarState.effectiveSidebarDisplayMode}
            hasAdminAccess={session.hasAdminAccess}
            identityRows={identityRows}
            isAuthenticated={session.isAuthenticated}
            isAuthShellRoute={session.isAuthShellRoute}
            mobileShellActive={sidebarState.mobileLayoutActive}
            navigationItems={navigationItems}
            onSetCompactRailPanels={sidebarState.setCompactRailPanels}
            onOpenChangePassword={handleOpenChangePassword}
            onSidebarDisplayModeChange={sidebarState.setSidebarDisplayMode}
            onSignOut={handleSignOut}
            onStartSidebarResize={sidebarState.startSidebarResize}
            pathname={location.pathname}
            restrictedSession={session.restrictedSession}
            sidebarShellStyle={sidebarShellStyle}
            sidebarWidth={sidebarState.sidebarWidth}
            theme={themeState.theme}
            toggleTheme={themeState.toggleTheme}
            tutorialState={session.tutorialState}
            setTheme={themeState.setTheme}
          >
            <Outlet />
          </AppShellFrame>
        </ConnectivityProvider>
        {session.isAuthenticated && isChangePasswordOpen ? (
          <Modal
            title="Reset password"
            onClose={() => setIsChangePasswordOpen(false)}
            panelClassName="modal-panel-medium"
          >
            <ChangePasswordForm
              forcePasswordReset={Boolean(session.authData?.force_password_reset)}
              onCompleted={async () => {
                setIsChangePasswordOpen(false);
              }}
            />
          </Modal>
        ) : null}
        {session.isAuthenticated && shellIntakeGate && isShellIntakeGateModalOpen ? (
          <Modal
            title={shellIntakeGate.title}
            headerAside={
              shellIntakeGate.blockLabel ? (
                <span className="panel-context-label">{shellIntakeGate.blockLabel}</span>
              ) : null
            }
            onClose={() => setIsShellIntakeGateModalOpen(false)}
            panelClassName="modal-panel-compact"
          >
            <div className="field-stack">
              <p>{shellIntakeGate.detail}</p>
              {shellIntakeGate.reason ? (
                <div className="panel-context-label">{shellIntakeGate.reason}</div>
              ) : null}
              <div className="modal-actions">
                <button
                  type="button"
                  className="primary-button"
                  onClick={() => setIsShellIntakeGateModalOpen(false)}
                >
                  Okay
                </button>
              </div>
            </div>
          </Modal>
        ) : null}
        {session.isAuthenticated && session.hasAdminAccess && isAdminDisplayTimezoneOpen ? (
          <Modal
            title="Admin display timezone"
            onClose={() => setIsAdminDisplayTimezoneOpen(false)}
            panelClassName="modal-panel-medium"
          >
            <div className="field-stack">
              <p className="field-hint">
                Affects admin-facing time display only. Study timezone is controlled separately by backend settings.
              </p>
              <div className="field-stack">
                <FieldLabel label="Timezone mode" />
                <label className="field-stack">
                  <span>
                    <input
                      type="radio"
                      checked={useBrowserDisplayTimezone}
                      onChange={() => setUseBrowserDisplayTimezone(true)}
                    />{" "}
                    Browser local (auto-detect)
                  </span>
                  <span className="panel-context-label">{browserTimeZone}</span>
                </label>
                <label className="field-stack">
                  <span>
                    <input
                      type="radio"
                      checked={!useBrowserDisplayTimezone}
                      onChange={() => setUseBrowserDisplayTimezone(false)}
                    />{" "}
                    Pinned admin display timezone
                  </span>
                  <input
                    list="admin-display-timezone-options"
                    value={useBrowserDisplayTimezone ? "" : timezoneDraft}
                    onChange={(event) => {
                      setUseBrowserDisplayTimezone(false);
                      setTimezoneDraft(event.target.value);
                    }}
                    placeholder="Start typing an IANA timezone"
                    disabled={useBrowserDisplayTimezone}
                  />
                  <datalist id="admin-display-timezone-options">
                    {timeZoneOptions.map((timeZone) => (
                      <option key={timeZone} value={timeZone} />
                    ))}
                  </datalist>
                </label>
              </div>
              <dl className="compact-details-list">
                <div className="compact-details-row">
                  <dt>Effective admin display</dt>
                  <dd>
                    {useBrowserDisplayTimezone
                      ? `Browser local (${browserTimeZone})`
                      : timezoneDraft.trim() || "—"}
                  </dd>
                </div>
                <div className="compact-details-row">
                  <dt>Study timezone</dt>
                  <dd>{session.authData?.study_timezone ?? "—"}</dd>
                </div>
              </dl>
              {timezoneError ? <div className="field-error">{timezoneError}</div> : null}
              <div className="study-clock-actions">
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => setIsAdminDisplayTimezoneOpen(false)}
                  disabled={updateMyPreferencesMutation.isPending}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="primary-button"
                  onClick={() => void handleSaveAdminDisplayTimezone()}
                  disabled={updateMyPreferencesMutation.isPending}
                >
                  {updateMyPreferencesMutation.isPending ? "Saving..." : "Save preference"}
                </button>
              </div>
            </div>
          </Modal>
        ) : null}
      </ToastProvider>
    </AppShellAuthContext.Provider>
  );
}
