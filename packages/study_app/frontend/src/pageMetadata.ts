import { CaseSummary, TaskContextResponse } from "./api/workflows";
import { AppViewMode } from "./appViewMode";
import { BreadcrumbItem } from "./components/PageNavBar";
import { CaseWorkflowView, WorkflowOrigin, WorkflowPersona } from "./workflowViews";
import {
  buildWorkflowCaseHref,
  workflowHomePath,
  workflowOriginFallbackHref,
} from "./workflowRouting";

export type SidebarNavItem = {
  id: string;
  label: string;
  to: string;
  title?: string;
  disabled?: boolean;
  onSelect?: () => void;
  matches: (pathname: string) => boolean;
  children?: SidebarNavItem[];
};

function taskNavigationItem(): SidebarNavItem {
  return {
    id: "task-dashboard",
    label: "Task Dashboard",
    to: "/",
    title: "Open the rater task dashboard.",
    matches: (pathname) =>
      pathname === "/" ||
      pathname === "/cases/new" ||
      pathname === "/tutorial" ||
      pathname.startsWith("/tutorial/") ||
      pathname.startsWith("/cases/") ||
      pathname.startsWith("/tasks/"),
    children: [
      {
        id: "new-case",
        label: "New Case",
        to: "/cases/new",
        title: "Start a new Anes-A case workflow.",
        matches: (pathname) => pathname === "/cases/new",
      },
      {
        id: "tutorial",
        label: "Tutorial",
        to: "/tutorial",
        title: "Open the guided walkthrough for Dashboard and Anes-A/B/C/D workflows.",
        matches: (pathname) => pathname === "/tutorial" || pathname.startsWith("/tutorial/"),
      },
    ],
  };
}

function adminNavigationItem(args?: { studyClockAvailable?: boolean }): SidebarNavItem {
  const children: SidebarNavItem[] = [
    {
      id: "progress",
      label: "Progress",
      to: "/admin/progress",
      title: "Review study-wide progress, specialty representation, and study-component completion.",
      matches: (pathname) => pathname === "/admin/progress",
    },
    {
      id: "cases",
      label: "Cases",
      to: "/admin/cases",
      title: "Review case-level study progress across blocks and workflows.",
      matches: (pathname) => pathname === "/admin/cases",
    },
    {
      id: "users",
      label: "Users",
      to: "/admin/users",
      title: "Manage user accounts, roles, and study eligibility.",
      matches: (pathname) => pathname === "/admin/users",
    },
    {
      id: "operations",
      label: "Operations",
      to: "/admin/exports",
      title: "Configure scheduler settings, export paths, and manual operations.",
      matches: (pathname) => pathname === "/admin/exports",
    },
  ];
  if (args?.studyClockAvailable) {
    children.splice(3, 0, {
      id: "study-clock",
      label: "Study Clock",
      to: "/admin/study-clock",
      title: "Simulate effective study time and reconcile lifecycle state.",
      matches: (pathname) => pathname === "/admin/study-clock",
    });
  }
  return {
    id: "admin-dashboard",
    label: "Admin Dashboard",
    to: "/admin",
    title: "Open the admin dashboard and operational control center.",
    matches: (pathname) =>
      pathname === "/admin" ||
      pathname.startsWith("/admin/") ||
      pathname.startsWith("/cases/") ||
      pathname.startsWith("/tasks/"),
    children,
  };
}

export function navigationItemsForUser(args: {
  hasAdminAccess: boolean;
  hasRaterAccess: boolean;
  appViewMode?: AppViewMode | null;
  studyClockAvailable?: boolean;
}): SidebarNavItem[] {
  if (args.appViewMode === "admin" && args.hasAdminAccess) {
    return [adminNavigationItem(args)];
  }
  if (args.appViewMode === "rater" && args.hasRaterAccess) {
    return [taskNavigationItem()];
  }
  const items: SidebarNavItem[] = [];
  if (args.hasRaterAccess) {
    items.push(taskNavigationItem());
  }
  if (args.hasAdminAccess) {
    items.push(adminNavigationItem(args));
  }
  return items;
}

export function dashboardBreadcrumbs(): BreadcrumbItem[] {
  return [{ label: "Task Dashboard" }];
}

function workflowRootCrumb(persona?: WorkflowPersona): BreadcrumbItem {
  return persona === "admin"
    ? { label: "Admin Dashboard", href: workflowHomePath(persona) }
    : { label: "Task Dashboard", href: workflowHomePath(persona) };
}

function workflowOriginCrumb(
  persona?: WorkflowPersona,
  origin?: WorkflowOrigin,
  returnHref?: string,
): BreadcrumbItem | null {
  if (persona !== "admin") {
    return null;
  }
  const href = workflowOriginFallbackHref({ origin, returnHref });
  if (!href) {
    return null;
  }
  switch (origin) {
    case "cases":
      return { label: "Cases", href };
    case "blocks":
      return { label: "Cases", href };
    case "users":
      return { label: "Users", href };
    case "operations":
      return { label: "Operations", href };
    default:
      return null;
  }
}

function caseHref(
  caseId: string,
  persona?: WorkflowPersona,
  origin?: WorkflowOrigin,
  returnHref?: string,
) {
  return buildWorkflowCaseHref({ caseId, persona, origin, returnHref });
}

export function adminBreadcrumbs(
  current:
    | "Dashboard"
    | "Progress"
    | "Cases"
    | "Users"
    | "Operations"
    | "Study Clock",
): BreadcrumbItem[] {
  if (current === "Dashboard") {
    return [{ label: "Admin Dashboard" }];
  }
  return [{ label: "Admin Dashboard", href: "/admin" }, { label: current }];
}

function anesATaskLabel(args: {
  subsetSelected: boolean | null;
  activeView: CaseWorkflowView;
}) {
  if (args.activeView === "manual_chart_review") {
    return "Anes-A Manual Chart Review & Plan";
  }
  const baseLabel =
    args.subsetSelected && ["utility_questionnaire", "submitted"].includes(args.activeView)
      ? "Anes-A Evaluation"
      : "Anes-A Workflow";
  return baseLabel;
}

function evaluationTaskLabel(role: TaskContextResponse["task"]["role"]) {
  const baseLabel = `Anes-${role} Evaluation`;
  return baseLabel;
}

export function caseWorkflowBreadcrumbs(args: {
  caseItem: CaseSummary;
  persona?: WorkflowPersona;
  origin?: WorkflowOrigin;
  activeView: CaseWorkflowView;
  readOnly: boolean;
  returnHref?: string;
}): BreadcrumbItem[] {
  const breadcrumbs: BreadcrumbItem[] = [workflowRootCrumb(args.persona)];
  const originCrumb = workflowOriginCrumb(args.persona, args.origin, args.returnHref);
  if (originCrumb) {
    breadcrumbs.push(originCrumb);
  }
  breadcrumbs.push(
    {
      label: args.caseItem.case_display_name,
      href: caseHref(args.caseItem.case_id, args.persona, args.origin, args.returnHref),
    },
    {
      label: anesATaskLabel({
        subsetSelected: args.caseItem.subset_selected,
        activeView: args.activeView,
      }),
    },
  );
  return breadcrumbs;
}

export function taskBreadcrumbs(args: {
  context: TaskContextResponse;
  persona?: WorkflowPersona;
  origin?: WorkflowOrigin;
  readOnly: boolean;
  returnHref?: string;
}): BreadcrumbItem[] {
  const breadcrumbs: BreadcrumbItem[] = [workflowRootCrumb(args.persona)];
  const originCrumb = workflowOriginCrumb(args.persona, args.origin, args.returnHref);
  if (originCrumb) {
    breadcrumbs.push(originCrumb);
  }
  breadcrumbs.push(
    {
      label: args.context.case.case_display_name,
      href: caseHref(args.context.case.case_id, args.persona, args.origin, args.returnHref),
    },
    { label: evaluationTaskLabel(args.context.task.role) },
  );
  return breadcrumbs;
}

export function loginPageMetadata() {
  return {
    title: "Login",
    description: undefined,
    badge: undefined,
  };
}

export function forgotPasswordPageMetadata() {
  return {
    title: "Forgot Password",
    description: "Request a reset link using your username or email address.",
    badge: undefined,
  };
}

export function resetPasswordPageMetadata() {
  return {
    title: "Reset Password",
    description: "Choose a new password using your reset link.",
    badge: undefined,
  };
}

export function changePasswordPageMetadata() {
  return {
    title: "Change Password",
    description: "Update your study-app password to continue.",
    badge: undefined,
  };
}

export function dashboardPageMetadata() {
  return {
    title: "Task Dashboard",
    description: undefined,
    breadcrumbs: dashboardBreadcrumbs(),
  };
}

export function newCasePageMetadata() {
  return {
    title: "Create Case",
    description: undefined,
    breadcrumbs: [
      { label: "Task Dashboard", href: "/" },
      { label: "New Case" },
    ] as BreadcrumbItem[],
  };
}

export function caseWorkflowPageMetadata(args: {
  caseItem: CaseSummary;
  persona?: WorkflowPersona;
  origin?: WorkflowOrigin;
  activeView: CaseWorkflowView;
  readOnly: boolean;
  returnHref?: string;
}) {
  const title = anesATaskLabel({
    subsetSelected: args.caseItem.subset_selected,
    activeView: args.activeView,
  });
  return {
    title: args.caseItem.case_display_name,
    description: `${title} · Case ID ${args.caseItem.case_id}${args.caseItem.anes_a_workflow_task_id ? ` · Task ID ${args.caseItem.anes_a_workflow_task_id}` : ""}`,
    breadcrumbs: caseWorkflowBreadcrumbs(args),
  };
}

export function taskPageMetadata(args: {
  context: TaskContextResponse;
  persona?: WorkflowPersona;
  origin?: WorkflowOrigin;
  readOnly: boolean;
  returnHref?: string;
}) {
  const title = evaluationTaskLabel(args.context.task.role);
  return {
    title: args.context.case.case_display_name,
    description: `${title} · Case ID ${args.context.case.case_id} · Task ID ${args.context.task.task_id}`,
    breadcrumbs: taskBreadcrumbs(args),
  };
}

export function adminPageMetadata(
  current:
    | "Dashboard"
    | "Progress"
    | "Cases"
    | "Users"
    | "Operations"
    | "Study Clock",
) {
  const metadata = {
    Dashboard: {
      title: "Admin Dashboard",
      description: "Operational overview, active notifications, and completion health.",
    },
    Progress: {
      title: "Progress",
      description:
        "Study-wide progress, specialty representation, and study-component completion with configurable target denominators.",
    },
    Cases: {
      title: "Cases",
      description:
        "Case-level study progress across blocks, subset selection, assignees, and workflow completion.",
    },
    Users: {
      title: "Users",
      description: "Manage user accounts, roles, and study eligibility.",
    },
    Operations: {
      title: "Operations",
      description:
        "Configure scheduler settings, export paths, manual operations, and background job status.",
    },
    "Study Clock": {
      title: "Study Clock",
      description:
        "Simulate effective study time for the entire app and reconcile lifecycle, overdue, and assignment concern state.",
    },
  } as const;
  return {
    ...metadata[current],
    breadcrumbs: adminBreadcrumbs(current),
  };
}

export function notFoundPageMetadata() {
  return {
    title: "Not Found",
    description: "The requested page does not exist.",
  };
}
