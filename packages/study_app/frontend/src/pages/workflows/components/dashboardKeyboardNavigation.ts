import { useCallback, useEffect, type KeyboardEvent as ReactKeyboardEvent, type RefObject } from "react";

const DASHBOARD_NAV_ITEM_SELECTOR = "[data-dashboard-nav-item]";
const DASHBOARD_TASK_NAV_ITEM_SELECTOR = '[data-dashboard-nav-item="task"]';
const DASHBOARD_ROLE_NAV_ITEM_SELECTOR = '[data-dashboard-nav-item="role"]';
const DASHBOARD_BLOCK_NAV_ITEM_SELECTOR = '[data-dashboard-nav-item="block"]';
const DASHBOARD_PENDING_TASK_NAV_ITEM_SELECTOR =
  `${DASHBOARD_TASK_NAV_ITEM_SELECTOR}[data-dashboard-nav-section="pending"]`;
const DASHBOARD_COMPLETED_TASK_NAV_ITEM_SELECTOR =
  `${DASHBOARD_TASK_NAV_ITEM_SELECTOR}[data-dashboard-nav-section="completed"]`;
const DASHBOARD_ROLE_BROWSER_SELECTOR = ".task-dashboard-role-browser";
const DASHBOARD_ROLE_BUTTON_SELECTOR = ".task-dashboard-role-button";
type DashboardTaskPanelKind = "pending" | "completed";

function isHTMLElement(value: EventTarget | Element | null): value is HTMLElement {
  return value instanceof HTMLElement;
}

function isEditableElement(element: HTMLElement) {
  return Boolean(
    element.closest(
      'input, textarea, select, button[aria-haspopup="listbox"], [contenteditable="true"]',
    ),
  );
}

function isHiddenForDashboardNavigation(element: HTMLElement) {
  const ownerWindow = element.ownerDocument.defaultView;
  let current: HTMLElement | null = element;

  while (current) {
    if (current.hidden) {
      return true;
    }

    const style = ownerWindow?.getComputedStyle?.(current);
    if (
      style &&
      (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse")
    ) {
      return true;
    }

    current = current.parentElement;
  }

  return false;
}

function isAvailableDashboardNavItem(element: HTMLElement) {
  return (
    element.getAttribute("aria-disabled") !== "true" &&
    !isHiddenForDashboardNavigation(element)
  );
}

function dashboardNavItems(container: HTMLElement) {
  return Array.from(container.querySelectorAll<HTMLElement>(DASHBOARD_NAV_ITEM_SELECTOR))
    .filter(isAvailableDashboardNavItem);
}

function dashboardNavItemsBySelector(container: HTMLElement, selector: string) {
  return Array.from(container.querySelectorAll<HTMLElement>(selector)).filter(isAvailableDashboardNavItem);
}

function dashboardBlockItems(container: HTMLElement) {
  return dashboardNavItemsBySelector(container, DASHBOARD_BLOCK_NAV_ITEM_SELECTOR);
}

function dashboardPendingTaskItems(container: HTMLElement) {
  return dashboardNavItemsBySelector(container, DASHBOARD_PENDING_TASK_NAV_ITEM_SELECTOR);
}

function dashboardCompletedTaskItems(container: HTMLElement) {
  return dashboardNavItemsBySelector(container, DASHBOARD_COMPLETED_TASK_NAV_ITEM_SELECTOR);
}

function focusDashboardItem(element: HTMLElement) {
  element.focus({ preventScroll: true });
  element.scrollIntoView?.({ block: "nearest", inline: "nearest" });
}

function preferredInitialDashboardItem(container: HTMLElement) {
  const blocks = dashboardBlockItems(container);

  return (
    blocks.find((element) => element.dataset.dashboardNavSelected === "true") ??
    blocks.find((element) => element.getAttribute("aria-selected") === "true") ??
    blocks[0] ??
    preferredTaskPanelEntry(container, "pending") ??
    preferredTaskPanelEntry(container, "completed")
  );
}

function selectedBlockDashboardItem(container: HTMLElement) {
  const blocks = dashboardBlockItems(container);

  return (
    blocks.find((element) => element.dataset.dashboardNavSelected === "true") ??
    blocks.find((element) => element.getAttribute("aria-selected") === "true") ??
    blocks[0] ??
    null
  );
}

function preferredTaskPanelEntry(container: HTMLElement, section: DashboardTaskPanelKind) {
  const taskSelector =
    section === "pending"
      ? DASHBOARD_PENDING_TASK_NAV_ITEM_SELECTOR
      : DASHBOARD_COMPLETED_TASK_NAV_ITEM_SELECTOR;

  return (
    selectedRoleButtonForSection(container, section) ??
    firstItem(dashboardNavItemsBySelector(container, taskSelector))
  );
}

function adjacentInList(
  items: HTMLElement[],
  current: HTMLElement,
  direction: "previous" | "next",
) {
  const currentIndex = items.indexOf(current);
  if (currentIndex < 0) {
    return null;
  }
  const nextIndex = direction === "previous" ? currentIndex - 1 : currentIndex + 1;
  return items[nextIndex] ?? null;
}

function firstItem(items: HTMLElement[]) {
  return items[0] ?? null;
}

function lastItem(items: HTMLElement[]) {
  return items[items.length - 1] ?? null;
}

function verticalDashboardNavigationTarget(
  container: HTMLElement,
  current: HTMLElement,
  key: "ArrowUp" | "ArrowDown",
) {
  const isDown = key === "ArrowDown";
  const blocks = dashboardBlockItems(container);
  const pendingTasks = dashboardPendingTaskItems(container);
  const completedTasks = dashboardCompletedTaskItems(container);

  if (current.matches(DASHBOARD_BLOCK_NAV_ITEM_SELECTOR)) {
    return (
      adjacentInList(blocks, current, isDown ? "next" : "previous") ??
      (isDown
        ? preferredTaskPanelEntry(container, "pending") ??
          preferredTaskPanelEntry(container, "completed")
        : null)
    );
  }

  if (current.matches(DASHBOARD_PENDING_TASK_NAV_ITEM_SELECTOR)) {
    return (
      adjacentInList(pendingTasks, current, isDown ? "next" : "previous") ??
      (isDown ? firstItem(completedTasks) : lastItem(blocks))
    );
  }

  if (current.matches(DASHBOARD_COMPLETED_TASK_NAV_ITEM_SELECTOR)) {
    return (
      adjacentInList(completedTasks, current, isDown ? "next" : "previous") ??
      (isDown ? null : lastItem(pendingTasks) ?? lastItem(blocks))
    );
  }

  return null;
}

function centerOf(element: HTMLElement) {
  const rect = element.getBoundingClientRect();
  return {
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}

function domOrderAdjacent(items: HTMLElement[], current: HTMLElement, direction: "previous" | "next") {
  const currentIndex = items.indexOf(current);
  if (currentIndex < 0) {
    return null;
  }
  const nextIndex = direction === "previous" ? currentIndex - 1 : currentIndex + 1;
  return items[nextIndex] ?? null;
}

function nearestItemForArrowKey(
  items: HTMLElement[],
  current: HTMLElement,
  key: string,
) {
  const currentCenter = centerOf(current);
  const withPosition = items
    .filter((item) => item !== current)
    .map((item) => ({ item, center: centerOf(item) }));
  const epsilon = 1;

  if (key === "ArrowUp" || key === "ArrowDown") {
    const isDown = key === "ArrowDown";
    const candidates = withPosition
      .filter(({ center }) =>
        isDown ? center.y > currentCenter.y + epsilon : center.y < currentCenter.y - epsilon,
      )
      .sort((left, right) => {
        const leftPrimary = Math.abs(left.center.y - currentCenter.y);
        const rightPrimary = Math.abs(right.center.y - currentCenter.y);
        if (leftPrimary !== rightPrimary) {
          return leftPrimary - rightPrimary;
        }
        return Math.abs(left.center.x - currentCenter.x) - Math.abs(right.center.x - currentCenter.x);
      });
    return candidates[0]?.item ?? domOrderAdjacent(items, current, isDown ? "next" : "previous");
  }

  const isRight = key === "ArrowRight";
  const candidates = withPosition
    .filter(({ center }) =>
      isRight ? center.x > currentCenter.x + epsilon : center.x < currentCenter.x - epsilon,
    )
    .sort((left, right) => {
      const leftPrimary = Math.abs(left.center.x - currentCenter.x);
      const rightPrimary = Math.abs(right.center.x - currentCenter.x);
      if (leftPrimary !== rightPrimary) {
        return leftPrimary - rightPrimary;
      }
      return Math.abs(left.center.y - currentCenter.y) - Math.abs(right.center.y - currentCenter.y);
    });
  return candidates[0]?.item ?? domOrderAdjacent(items, current, isRight ? "next" : "previous");
}

function selectedRoleButtonForTask(current: HTMLElement) {
  if (!current.matches(DASHBOARD_TASK_NAV_ITEM_SELECTOR)) {
    return null;
  }

  const roleBrowser = current.closest<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR);
  if (!roleBrowser) {
    return null;
  }

  return (
    roleBrowser.querySelector<HTMLElement>(
      `${DASHBOARD_ROLE_BUTTON_SELECTOR}[aria-pressed="true"]`,
    ) ?? roleBrowser.querySelector<HTMLElement>(DASHBOARD_ROLE_BUTTON_SELECTOR)
  );
}

function roleButtonsForBrowser(roleBrowser: HTMLElement) {
  return Array.from(
    roleBrowser.querySelectorAll<HTMLElement>(DASHBOARD_ROLE_BUTTON_SELECTOR),
  ).filter(isAvailableDashboardNavItem);
}

function roleBrowserForSection(container: HTMLElement, section: DashboardTaskPanelKind) {
  return (
    Array.from(container.querySelectorAll<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR)).find(
      (roleBrowser) =>
        Boolean(
          roleBrowser.querySelector(
            `${DASHBOARD_ROLE_BUTTON_SELECTOR}[data-dashboard-nav-section="${section}"]`,
          ),
        ),
    ) ?? null
  );
}

function roleButtonForRole(roleBrowser: HTMLElement, role: string) {
  return roleBrowser.querySelector<HTMLElement>(
    `${DASHBOARD_ROLE_BUTTON_SELECTOR}[data-dashboard-nav-role="${role}"]`,
  );
}

function selectedRoleButtonIndex(roleButtons: HTMLElement[]) {
  const selectedIndex = roleButtons.findIndex(
    (roleButton) => roleButton.getAttribute("aria-pressed") === "true",
  );
  return selectedIndex >= 0 ? selectedIndex : 0;
}

function selectedRoleButtonForBrowser(roleBrowser: HTMLElement) {
  return (
    roleBrowser.querySelector<HTMLElement>(
      `${DASHBOARD_ROLE_BUTTON_SELECTOR}[aria-pressed="true"]`,
    ) ?? roleBrowser.querySelector<HTMLElement>(DASHBOARD_ROLE_BUTTON_SELECTOR)
  );
}

function selectedRoleButtonForSection(container: HTMLElement, section: DashboardTaskPanelKind) {
  const roleBrowser = roleBrowserForSection(container, section);
  if (!roleBrowser) {
    return null;
  }
  return selectedRoleButtonForBrowser(roleBrowser);
}

function taskItemsForBrowser(roleBrowser: HTMLElement) {
  return dashboardNavItemsBySelector(roleBrowser, DASHBOARD_TASK_NAV_ITEM_SELECTOR);
}

function clickRoleAndFocus(args: {
  direction: "previous" | "next";
  focusMode: "rail" | "task";
  roleButton: HTMLElement;
}) {
  args.roleButton.click();

  if (args.focusMode === "rail") {
    focusDashboardItem(args.roleButton);
    return;
  }

  window.setTimeout(() => {
    const roleBrowser = args.roleButton.closest<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR);
    if (!roleBrowser) {
      focusDashboardItem(args.roleButton);
      return;
    }
    const taskItems = taskItemsForBrowser(roleBrowser);
    const taskTarget = args.direction === "next" ? firstItem(taskItems) : lastItem(taskItems);
    const selectedRoleButton = selectedRoleButtonForBrowser(roleBrowser);

    if (taskTarget) {
      focusDashboardItem(taskTarget);
      return;
    }
    if (selectedRoleButton) {
      focusDashboardItem(selectedRoleButton);
    }
  }, 0);
}

function focusBottomBlockRow(container: HTMLElement) {
  const blocks = dashboardBlockItems(container);
  const target = lastItem(blocks);
  if (!target) {
    return false;
  }
  focusDashboardItem(target);
  return true;
}

function moveAcrossRoleBoundary(args: {
  container: HTMLElement;
  direction: "previous" | "next";
  focusMode: "rail" | "task";
  roleBrowser: HTMLElement;
}) {
  const selectedRoleButton = selectedRoleButtonForBrowser(args.roleBrowser);
  if (!selectedRoleButton) {
    return false;
  }

  const roleButtons = roleButtonsForBrowser(args.roleBrowser);
  const nextRoleIndex =
    selectedRoleButtonIndex(roleButtons) + (args.direction === "next" ? 1 : -1);
  const nextRoleButton = roleButtons[nextRoleIndex];
  if (nextRoleButton) {
    clickRoleAndFocus({
      direction: args.direction,
      focusMode: args.focusMode,
      roleButton: nextRoleButton,
    });
    return true;
  }

  const section = selectedRoleButton.dataset.dashboardNavSection as
    | DashboardTaskPanelKind
    | undefined;

  if (section === "pending" && args.direction === "previous") {
    return focusBottomBlockRow(args.container);
  }

  if (section === "pending" && args.direction === "next") {
    const completedBrowser = roleBrowserForSection(args.container, "completed");
    const completedAnesAButton = completedBrowser ? roleButtonForRole(completedBrowser, "A") : null;
    if (!completedAnesAButton) {
      return false;
    }
    clickRoleAndFocus({
      direction: "next",
      focusMode: args.focusMode,
      roleButton: completedAnesAButton,
    });
    return true;
  }

  if (section === "completed" && args.direction === "previous") {
    const pendingBrowser = roleBrowserForSection(args.container, "pending");
    const pendingAnesDButton = pendingBrowser ? roleButtonForRole(pendingBrowser, "D") : null;
    if (!pendingAnesDButton) {
      return false;
    }
    clickRoleAndFocus({
      direction: "previous",
      focusMode: args.focusMode,
      roleButton: pendingAnesDButton,
    });
    return true;
  }

  return false;
}

function moveRoleButtonVertically(
  container: HTMLElement,
  current: HTMLElement,
  key: "ArrowUp" | "ArrowDown",
) {
  if (!current.matches(DASHBOARD_ROLE_NAV_ITEM_SELECTOR)) {
    return false;
  }

  const isDown = key === "ArrowDown";
  const roleBrowser = current.closest<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR);
  if (!roleBrowser) {
    return false;
  }

  return moveAcrossRoleBoundary({
    container,
    direction: isDown ? "next" : "previous",
    focusMode: "rail",
    roleBrowser,
  });
}

function moveTaskVertically(
  container: HTMLElement,
  current: HTMLElement,
  key: "ArrowUp" | "ArrowDown",
) {
  if (!current.matches(DASHBOARD_TASK_NAV_ITEM_SELECTOR)) {
    return false;
  }

  const roleBrowser = current.closest<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR);
  if (!roleBrowser) {
    return false;
  }

  const taskItems = taskItemsForBrowser(roleBrowser);
  const currentTaskIndex = taskItems.indexOf(current);
  if (currentTaskIndex < 0) {
    return false;
  }

  const isDown = key === "ArrowDown";
  const adjacentTask = taskItems[currentTaskIndex + (isDown ? 1 : -1)];
  if (adjacentTask) {
    focusDashboardItem(adjacentTask);
    return true;
  }

  return moveAcrossRoleBoundary({
    container,
    direction: isDown ? "next" : "previous",
    focusMode: "task",
    roleBrowser,
  });
}

function moveHorizontallyBetweenRoleAndTasks(current: HTMLElement, key: "ArrowLeft" | "ArrowRight") {
  if (current.matches(DASHBOARD_TASK_NAV_ITEM_SELECTOR)) {
    if (key === "ArrowRight") {
      return true;
    }
    const roleButton = selectedRoleButtonForTask(current);
    if (!roleButton) {
      return false;
    }
    focusDashboardItem(roleButton);
    return true;
  }

  if (current.matches(DASHBOARD_ROLE_NAV_ITEM_SELECTOR)) {
    if (key === "ArrowLeft") {
      return true;
    }
    const roleBrowser = current.closest<HTMLElement>(DASHBOARD_ROLE_BROWSER_SELECTOR);
    if (!roleBrowser) {
      return false;
    }
    const firstTask = firstItem(taskItemsForBrowser(roleBrowser));
    if (firstTask) {
      focusDashboardItem(firstTask);
    }
    return true;
  }

  return false;
}

function dashboardSectionTabTarget(
  container: HTMLElement,
  current: HTMLElement,
  shiftKey: boolean,
) {
  if (current.matches(DASHBOARD_BLOCK_NAV_ITEM_SELECTOR)) {
    if (shiftKey) {
      return null;
    }
    return (
      preferredTaskPanelEntry(container, "pending") ??
      preferredTaskPanelEntry(container, "completed")
    );
  }

  if (
    current.matches(DASHBOARD_ROLE_NAV_ITEM_SELECTOR) ||
    current.matches(DASHBOARD_TASK_NAV_ITEM_SELECTOR)
  ) {
    const section = current.dataset.dashboardNavSection as DashboardTaskPanelKind | undefined;

    if (section === "pending") {
      return shiftKey
        ? selectedBlockDashboardItem(container)
        : preferredTaskPanelEntry(container, "completed");
    }

    if (section === "completed") {
      return shiftKey ? preferredTaskPanelEntry(container, "pending") : null;
    }
  }

  return null;
}

export function focusInitialDashboardNavigationItem(container: HTMLElement) {
  const target = preferredInitialDashboardItem(container);
  if (!target) {
    return false;
  }
  focusDashboardItem(target);
  return document.activeElement === target;
}

export function handleDashboardNavigationKeyDown(
  event: ReactKeyboardEvent<HTMLElement>,
  container: HTMLElement | null,
) {
  if (!container || !["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Tab"].includes(event.key)) {
    return;
  }
  if (!isHTMLElement(event.target) || isEditableElement(event.target)) {
    return;
  }

  const current = event.target.closest<HTMLElement>(DASHBOARD_NAV_ITEM_SELECTOR);
  if (!current || !container.contains(current)) {
    return;
  }

  if (event.key === "Tab") {
    const target = dashboardSectionTabTarget(container, current, event.shiftKey);
    if (!target) {
      return;
    }
    event.preventDefault();
    focusDashboardItem(target);
    return;
  }

  if (
    (event.key === "ArrowUp" || event.key === "ArrowDown") &&
    (moveRoleButtonVertically(container, current, event.key) ||
      moveTaskVertically(container, current, event.key))
  ) {
    event.preventDefault();
    return;
  }

  if (
    (event.key === "ArrowLeft" || event.key === "ArrowRight") &&
    moveHorizontallyBetweenRoleAndTasks(current, event.key)
  ) {
    event.preventDefault();
    return;
  }

  const target =
    event.key === "ArrowUp" || event.key === "ArrowDown"
      ? verticalDashboardNavigationTarget(container, current, event.key)
      : nearestItemForArrowKey(dashboardNavItems(container), current, event.key);
  if (!target) {
    return;
  }
  event.preventDefault();
  focusDashboardItem(target);
}

export function useDashboardKeyboardNavigation(containerRef: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const handleDocumentKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Tab" || event.shiftKey || event.defaultPrevented) {
        return;
      }
      const container = containerRef.current;
      if (!container) {
        return;
      }
      if (document.body.classList.contains("modal-open") || document.querySelector(".modal-overlay")) {
        return;
      }
      const activeElement = document.activeElement;
      if (
        activeElement &&
        activeElement !== document.body &&
        activeElement !== document.documentElement
      ) {
        return;
      }
      if (focusInitialDashboardNavigationItem(container)) {
        event.preventDefault();
        event.stopPropagation();
      }
    };

    document.addEventListener("keydown", handleDocumentKeyDown, true);
    return () => document.removeEventListener("keydown", handleDocumentKeyDown, true);
  }, [containerRef]);

  return useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      handleDashboardNavigationKeyDown(event, containerRef.current);
    },
    [containerRef],
  );
}
