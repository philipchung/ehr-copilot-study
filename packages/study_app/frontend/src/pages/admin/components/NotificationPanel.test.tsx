import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NotificationPanel } from "./NotificationPanel";
import type { AdminNotificationSummary } from "../../../api/admin";

const navigateMock = vi.fn().mockResolvedValue(undefined);

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
}));

vi.mock("../../../components/common/PageScaffold", () => ({
  ActionButton: (props: {
    label: string;
    onClick?: () => void | Promise<void>;
    disabled?: boolean;
  }) => (
    <button type="button" onClick={() => void props.onClick?.()} disabled={props.disabled}>
      {props.label}
    </button>
  ),
}));

vi.mock("../../../components/HelpTip", () => ({
  HelpTip: (props: { text: string }) => <span>{props.text}</span>,
}));

function buildNotification(overrides?: Partial<AdminNotificationSummary>): AdminNotificationSummary {
  return {
    id: "notification-1",
    title: "Review case",
    message: "Open the related case review.",
    category: "operations",
    severity: "warning",
    created_at: "2026-04-05T10:15:00Z",
    last_occurred_at: "2026-04-05T12:45:00Z",
    read_at: null,
    dismissed_at: null,
    entity_id: null,
    entity_type: null,
    fingerprint: null,
    occurrence_count: 1,
    action_path: "/admin/cases?case_id=CASE-1",
    ...overrides,
  };
}

describe("NotificationPanel", () => {
  beforeEach(() => {
    navigateMock.mockClear();
  });

  it("normalizes same-origin absolute action links before navigating", () => {
    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            action_path: `${window.location.origin}/admin/cases?case_id=CASE-1`,
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const link = screen.getByRole("link", { name: "Open related page" });
    expect(link).toHaveAttribute("href", "/admin/cases?case_id=CASE-1");

    fireEvent.click(link);

    expect(navigateMock).toHaveBeenCalledWith({
      href: "/admin/cases?case_id=CASE-1",
    });
  });

  it("preserves modified-click behavior for action links", () => {
    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            action_path: "/admin/cases?case_id=CASE-1",
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const link = screen.getByRole("link", { name: "Open related page" });
    const clickEvent = new Event("click", { bubbles: true, cancelable: true });
    Object.defineProperties(clickEvent, {
      altKey: { value: false },
      button: { value: 0 },
      ctrlKey: { value: false },
      metaKey: { value: true },
      shiftKey: { value: false },
    });
    link.dispatchEvent(clickEvent);

    expect(clickEvent.defaultPrevented).toBe(false);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("suppresses invalid action links", () => {
    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            action_path: "https://",
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.queryByRole("link", { name: "Open related page" })).not.toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("filters notifications by read state and updates bulk counts", () => {
    const onBulkRead = vi.fn().mockResolvedValue(undefined);

    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            id: "notification-unread",
            title: "Unread critical",
            severity: "critical",
            read_at: null,
          }),
          buildNotification({
            id: "notification-read",
            title: "Read info",
            severity: "info",
            read_at: "2026-04-05T13:00:00Z",
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={onBulkRead}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Unread" }));

    expect(screen.getByText("Unread critical")).toBeInTheDocument();
    expect(screen.queryByText("Read info")).not.toBeInTheDocument();

    const bulkReadButton = screen.getByRole("button", { name: "Mark visible read (1)" });
    fireEvent.click(bulkReadButton);

    expect(onBulkRead).toHaveBeenCalledWith(["notification-unread"]);
  });

  it("marks the active filter buttons with aria-pressed", () => {
    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            category: "operations",
            severity: "warning",
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByRole("button", { name: "All severities" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Unread" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "All categories" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Warning" })).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(screen.getByRole("button", { name: "Warning" }));
    fireEvent.click(screen.getByRole("button", { name: "Operations" }));

    expect(screen.getByRole("button", { name: "All severities" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Warning" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "All categories" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Operations" })).toHaveAttribute("aria-pressed", "true");
  });

  it("prioritizes unread critical and warning notifications in command-center mode", () => {
    render(
      <NotificationPanel
        variant="command-center"
        notifications={[
          buildNotification({
            id: "read-critical-recent",
            title: "Read critical recent",
            severity: "critical",
            last_occurred_at: "2026-04-05T16:00:00Z",
            read_at: "2026-04-05T16:05:00Z",
          }),
          buildNotification({
            id: "unread-info-newer",
            title: "Unread info newer",
            severity: "info",
            last_occurred_at: "2026-04-05T15:00:00Z",
            read_at: null,
          }),
          buildNotification({
            id: "unread-warning-older",
            title: "Unread warning older",
            severity: "warning",
            last_occurred_at: "2026-04-05T12:00:00Z",
            read_at: null,
          }),
          buildNotification({
            id: "unread-critical-older",
            title: "Unread critical older",
            severity: "critical",
            last_occurred_at: "2026-04-05T10:00:00Z",
            read_at: null,
          }),
          buildNotification({
            id: "unread-warning-newer",
            title: "Unread warning newer",
            severity: "warning",
            last_occurred_at: "2026-04-05T13:00:00Z",
            read_at: null,
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByRole("heading", { name: /Issues Inbox/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "All read states" }));

    const titles = [
      "Unread critical older",
      "Unread warning newer",
      "Unread warning older",
      "Unread info newer",
      "Read critical recent",
    ];
    const renderedTitles = screen.getAllByText(
      /Unread critical older|Unread warning newer|Unread warning older|Unread info newer|Read critical recent/,
    );

    expect(renderedTitles.map((title) => title.textContent)).toEqual(titles);
  });

  it("disables per-notification read actions for already read items", () => {
    render(
      <NotificationPanel
        notifications={[
          buildNotification({
            id: "notification-read",
            title: "Read warning",
            read_at: "2026-04-05T13:00:00Z",
          }),
        ]}
        onRead={vi.fn().mockResolvedValue(undefined)}
        onDismiss={vi.fn().mockResolvedValue(undefined)}
        onBulkRead={vi.fn().mockResolvedValue(undefined)}
        onBulkDismiss={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Read" }));
    expect(screen.getByRole("button", { name: "Mark read" })).toBeDisabled();
  });
});
