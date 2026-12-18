import { useMemo, useState, type MouseEvent } from "react";

import { useNavigate } from "@tanstack/react-router";

import { AdminNotificationSummary } from "../../../api/admin";
import { navigateSameOriginAppHref, toSameOriginInternalHref } from "../../../appNavigation";
import { ArrowUpRightIcon, CheckCircleIcon, XCircleIcon } from "../../../components/Icons";
import { ActionButton } from "../../../components/common/PageScaffold";
import { formatDateTimeLabel, humanizeTaskStatus } from "../../../pageUtils";
import { HelpTip } from "../../../components/HelpTip";

const notificationSeverityRank: Record<AdminNotificationSummary["severity"], number> = {
  critical: 0,
  warning: 1,
  info: 2,
};

type NotificationPanelVariant = "default" | "command-center";

function getCommandCenterRank(notification: AdminNotificationSummary): number {
  if (notification.read_at) {
    return 3;
  }
  if (notification.severity === "critical") {
    return 0;
  }
  if (notification.severity === "warning") {
    return 1;
  }
  return 2;
}

export function NotificationPanel(props: {
  notifications: AdminNotificationSummary[];
  onRead: (notificationId: string) => Promise<void>;
  onDismiss: (notificationId: string) => Promise<void>;
  onBulkRead: (notificationIds: string[]) => Promise<void>;
  onBulkDismiss: (notificationIds: string[]) => Promise<void>;
  variant?: NotificationPanelVariant;
}) {
  const navigate = useNavigate();
  const variant = props.variant ?? "default";
  const isCommandCenter = variant === "command-center";
  const [severityFilter, setSeverityFilter] = useState<"all" | AdminNotificationSummary["severity"]>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [readFilter, setReadFilter] = useState<"all" | "unread" | "read">("unread");
  const [pendingActionKey, setPendingActionKey] = useState<string | null>(null);
  const categories = useMemo(
    () => Array.from(new Set(props.notifications.map((notification) => notification.category))).sort(),
    [props.notifications],
  );
  const visibleNotifications = useMemo(
    () =>
      props.notifications
        .filter((notification) => {
          if (severityFilter !== "all" && notification.severity !== severityFilter) {
            return false;
          }
          if (categoryFilter !== "all" && notification.category !== categoryFilter) {
            return false;
          }
          if (readFilter === "unread" && notification.read_at) {
            return false;
          }
          if (readFilter === "read" && !notification.read_at) {
            return false;
          }
          return true;
        })
        .sort((left, right) => {
          if (isCommandCenter) {
            const rankDelta = getCommandCenterRank(left) - getCommandCenterRank(right);
            if (rankDelta !== 0) {
              return rankDelta;
            }
            return new Date(right.last_occurred_at).getTime() - new Date(left.last_occurred_at).getTime();
          }
          const severityDelta = notificationSeverityRank[left.severity] - notificationSeverityRank[right.severity];
          if (severityDelta !== 0) {
            return severityDelta;
          }
          return new Date(right.last_occurred_at).getTime() - new Date(left.last_occurred_at).getTime();
        }),
    [categoryFilter, isCommandCenter, props.notifications, readFilter, severityFilter],
  );
  const visibleUnreadIds = visibleNotifications.filter((notification) => !notification.read_at).map((notification) => notification.id);
  const visibleIds = visibleNotifications.map((notification) => notification.id);
  const summaryMetrics = useMemo(
    () => ({
      active: props.notifications.length,
      unread: props.notifications.filter((notification) => !notification.read_at).length,
      critical: props.notifications.filter((notification) => notification.severity === "critical").length,
    }),
    [props.notifications],
  );

  const openActionPath = async (
    event: MouseEvent<HTMLAnchorElement>,
    actionPath: string,
  ) => {
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    event.preventDefault();
    await navigateSameOriginAppHref({
      href: actionPath,
      navigate: ({ href }) =>
        navigate({
          href,
        }),
    });
  };

  const runAction = async (actionKey: string, action: () => Promise<void>) => {
    if (pendingActionKey) {
      return;
    }
    setPendingActionKey(actionKey);
    try {
      await action();
    } finally {
      setPendingActionKey(null);
    }
  };

  return (
    <div
      className={`page-card field-stack dashboard-notification-panel${
        isCommandCenter ? " dashboard-notification-panel-command-center" : ""
      }`}
    >
      <h3 className={`inline-help${isCommandCenter ? " dashboard-notification-command-center-title" : ""}`}>
        <span>{isCommandCenter ? "Issues Inbox" : "Notifications"}</span>
        <HelpTip text="Operational messages for admins. Critical items should be addressed promptly; warnings flag issues to review; info messages record successful operational events." />
      </h3>
      <div className={`dashboard-notification-summary-grid${isCommandCenter ? " dashboard-notification-summary-grid-dense" : ""}`}>
        <span className="dashboard-notification-summary-pill">Active {summaryMetrics.active}</span>
        <span className="dashboard-notification-summary-pill">Unread {summaryMetrics.unread}</span>
        <span className="dashboard-notification-summary-pill">Critical {summaryMetrics.critical}</span>
      </div>
      <div className={`field-stack dashboard-notification-toolbar${isCommandCenter ? " dashboard-notification-toolbar-dense" : ""}`}>
        <div className="filter-chip-row" role="group" aria-label="Notification severity filters">
          {(["all", "critical", "warning", "info"] as const).map((severity) => (
            <button
              key={`severity-${severity}`}
              type="button"
              className={`filter-chip${severityFilter === severity ? " active" : ""}`}
              aria-pressed={severityFilter === severity}
              onClick={() => setSeverityFilter(severity)}
            >
              {severity === "all" ? "All severities" : humanizeTaskStatus(severity)}
            </button>
          ))}
        </div>
        <div className="filter-chip-row" role="group" aria-label="Notification read state filters">
          {(["all", "unread", "read"] as const).map((state) => (
            <button
              key={`read-${state}`}
              type="button"
              className={`filter-chip${readFilter === state ? " active" : ""}`}
              aria-pressed={readFilter === state}
              onClick={() => setReadFilter(state)}
            >
              {state === "all" ? "All read states" : state === "unread" ? "Unread" : "Read"}
            </button>
          ))}
        </div>
        <div className="filter-chip-row" role="group" aria-label="Notification category filters">
          <button
            type="button"
            className={`filter-chip${categoryFilter === "all" ? " active" : ""}`}
            aria-pressed={categoryFilter === "all"}
            onClick={() => setCategoryFilter("all")}
          >
            All categories
          </button>
          {categories.map((category) => (
            <button
              key={`category-${category}`}
              type="button"
              className={`filter-chip${categoryFilter === category ? " active" : ""}`}
              aria-pressed={categoryFilter === category}
              onClick={() => setCategoryFilter(category)}
            >
              {humanizeTaskStatus(category)}
            </button>
          ))}
        </div>
        <div className="dashboard-notification-bulk-bar">
          <div className="panel-context-label">
            Showing {visibleNotifications.length} of {props.notifications.length}
          </div>
          <ActionButton
            label={`Mark visible read (${visibleUnreadIds.length})`}
            help="Mark all currently visible notifications as read."
            disabled={!visibleUnreadIds.length || pendingActionKey !== null}
            onClick={() => void runAction("bulk-read", () => props.onBulkRead(visibleUnreadIds))}
          />
          <ActionButton
            label={`Dismiss visible (${visibleIds.length})`}
            help="Dismiss all currently visible notifications from the active inbox."
            disabled={!visibleIds.length || pendingActionKey !== null}
            onClick={() => void runAction("bulk-dismiss", () => props.onBulkDismiss(visibleIds))}
          />
        </div>
      </div>
      <div className={`dashboard-notification-list${isCommandCenter ? " dashboard-notification-list-dense" : ""}`}>
        {visibleNotifications.length ? (
          visibleNotifications.map((notification) => {
            const actionHref = notification.action_path
              ? toSameOriginInternalHref(notification.action_path)
              : null;
            return (
              <div
                key={notification.id}
                className={`dashboard-notification-card dashboard-notification-card-${notification.severity}${
                  isCommandCenter ? " dashboard-notification-card-command-center" : ""
                }`}
              >
                <div className="dashboard-notification-card-main">
                  <div className="dashboard-notification-chip-row">
                    <span className={`dashboard-notification-chip dashboard-notification-chip-${notification.severity}`}>
                      {humanizeTaskStatus(notification.severity)}
                    </span>
                    <span className="dashboard-notification-chip">
                      {notification.read_at ? "Read" : "Unread"}
                    </span>
                    <span className="dashboard-notification-chip">
                      {humanizeTaskStatus(notification.category)}
                    </span>
                    {notification.occurrence_count > 1 ? (
                      <span className="dashboard-notification-chip">
                        Occurred {notification.occurrence_count} times
                      </span>
                    ) : null}
                  </div>
                  <strong>{notification.title}</strong>
                  <div>{notification.message}</div>
                  <div className="panel-context-label dashboard-notification-facts">
                    <span>Last seen {formatDateTimeLabel(notification.last_occurred_at)}</span>
                    {notification.occurrence_count > 1 ? (
                      <span>Occurred {notification.occurrence_count} times</span>
                    ) : null}
                  </div>
                </div>
                <div className="dashboard-notification-actions dashboard-notification-inline-actions">
                  {actionHref ? (
                    <a
                      href={actionHref}
                      className="icon-button dashboard-notification-icon-action dashboard-notification-primary-link"
                      aria-label="Open related page"
                      title="Open related page"
                      onClick={(event) => void openActionPath(event, actionHref)}
                    >
                      <ArrowUpRightIcon />
                    </a>
                  ) : null}
                  <button
                    type="button"
                    className="icon-button dashboard-notification-icon-action"
                    aria-label="Mark read"
                    title="Mark this notification as read while keeping it visible in the admin inbox."
                    onClick={() => void runAction(`read:${notification.id}`, () => props.onRead(notification.id))}
                    disabled={Boolean(notification.read_at) || pendingActionKey !== null}
                  >
                    <CheckCircleIcon />
                  </button>
                  <button
                    type="button"
                    className="icon-button dashboard-notification-icon-action"
                    aria-label="Dismiss"
                    title="Hide this notification from the active inbox after you have reviewed it."
                    onClick={() => void runAction(`dismiss:${notification.id}`, () => props.onDismiss(notification.id))}
                    disabled={pendingActionKey !== null}
                  >
                    <XCircleIcon />
                  </button>
                </div>
              </div>
            );
          })
        ) : (
          <div>No notifications match the current filters.</div>
        )}
      </div>
    </div>
  );
}
