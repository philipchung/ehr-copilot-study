import { type ComponentType, type LazyExoticComponent, Suspense } from "react";

import { createRootRoute, createRoute, createRouter } from "@tanstack/react-router";

import { AppShell } from "./app-shell/AppShell";
import { lazyRouteComponent } from "./appUpdateRecovery";
import { LegacyRaterProgressRedirect, TutorialEntryRedirect } from "./app-shell/routeRedirects";
import { RouteFallback } from "./components/common/RouteFallback";
import {
  sanitizeAdminCasesSearch,
  sanitizeAdminDashboardSearch,
  sanitizeAdminOperationsSearch,
  sanitizeAdminProgressSearch,
  sanitizeAdminUsersSearch,
} from "./pages/admin/workspace";
import { sanitizeTutorialSearch } from "./tutorialGuidance";
import { sanitizeCaseWorkflowSearch, sanitizeTaskWorkflowSearch } from "./workflowViews";

const LoginPage = lazyRouteComponent(() =>
  import("./pages/auth/LoginPage").then((module) => ({ default: module.LoginPage })),
);
const ChangePasswordPage = lazyRouteComponent(() =>
  import("./pages/auth/ChangePasswordPage").then((module) => ({
    default: module.ChangePasswordPage,
  })),
);
const ForgotPasswordPage = lazyRouteComponent(() =>
  import("./pages/auth/ForgotPasswordPage").then((module) => ({
    default: module.ForgotPasswordPage,
  })),
);
const ResetPasswordPage = lazyRouteComponent(() =>
  import("./pages/auth/ResetPasswordPage").then((module) => ({
    default: module.ResetPasswordPage,
  })),
);
const DashboardPage = lazyRouteComponent(() =>
  import("./pages/workflows/DashboardPage").then((module) => ({ default: module.DashboardPage })),
);
const NewCasePage = lazyRouteComponent(() =>
  import("./pages/workflows/NewCasePage").then((module) => ({ default: module.NewCasePage })),
);
const CaseWorkflowPage = lazyRouteComponent(() =>
  import("./pages/workflows/CaseWorkflowPage").then((module) => ({
    default: module.CaseWorkflowPage,
  })),
);
const TaskDetailPage = lazyRouteComponent(() =>
  import("./pages/workflows/TaskDetailPage").then((module) => ({ default: module.TaskDetailPage })),
);
const TutorialPage = lazyRouteComponent(() =>
  import("./pages/tutorial/TutorialPage").then((module) => ({ default: module.TutorialPage })),
);
const AdminDashboardPage = lazyRouteComponent(() =>
  import("./pages/admin/AdminDashboardPage").then((module) => ({
    default: module.AdminDashboardPage,
  })),
);
const AdminProgressPage = lazyRouteComponent(() =>
  import("./pages/admin/AdminProgressPage").then((module) => ({
    default: module.AdminProgressPage,
  })),
);
const CasesPage = lazyRouteComponent(() =>
  import("./pages/admin/CasesPage").then((module) => ({ default: module.CasesPage })),
);
const UsersPage = lazyRouteComponent(() =>
  import("./pages/admin/UsersPage").then((module) => ({ default: module.UsersPage })),
);
const ExportsPage = lazyRouteComponent(() =>
  import("./pages/admin/ExportsPage").then((module) => ({ default: module.ExportsPage })),
);
const StudyClockPage = lazyRouteComponent(() =>
  import("./pages/admin/StudyClockPage").then((module) => ({
    default: module.StudyClockPage,
  })),
);
const NotFoundPage = lazyRouteComponent(() =>
  import("./pages/misc/NotFoundPage").then((module) => ({ default: module.NotFoundPage })),
);

function withRouteSuspense(Component: LazyExoticComponent<ComponentType>) {
  return function RouteComponent() {
    return (
      <Suspense fallback={<RouteFallback />}>
        <Component />
      </Suspense>
    );
  };
}

const rootRoute = createRootRoute({
  component: AppShell,
  notFoundComponent: withRouteSuspense(NotFoundPage),
});

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: withRouteSuspense(LoginPage),
});

const changePasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/change-password",
  component: withRouteSuspense(ChangePasswordPage),
});

const forgotPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/forgot-password",
  component: withRouteSuspense(ForgotPasswordPage),
});

const resetPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password",
  component: withRouteSuspense(ResetPasswordPage),
});

const dashboardRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: withRouteSuspense(DashboardPage),
});

const newCaseRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cases/new",
  component: withRouteSuspense(NewCasePage),
});

const progressRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/progress",
  component: LegacyRaterProgressRedirect,
});

const tutorialEntryRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tutorial",
  component: TutorialEntryRedirect,
});

const tutorialRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tutorial/$sectionId",
  validateSearch: sanitizeTutorialSearch,
  component: withRouteSuspense(TutorialPage),
});

const caseWorkflowRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cases/$caseId",
  validateSearch: sanitizeCaseWorkflowSearch,
  component: withRouteSuspense(CaseWorkflowPage),
});

const taskRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tasks/$taskId",
  validateSearch: sanitizeTaskWorkflowSearch,
  component: withRouteSuspense(TaskDetailPage),
});

const adminRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin",
  validateSearch: sanitizeAdminDashboardSearch,
  component: withRouteSuspense(AdminDashboardPage),
});

const adminProgressRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin/progress",
  validateSearch: sanitizeAdminProgressSearch,
  component: withRouteSuspense(AdminProgressPage),
});

const adminCasesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin/cases",
  validateSearch: sanitizeAdminCasesSearch,
  component: withRouteSuspense(CasesPage),
});

const usersRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin/users",
  validateSearch: sanitizeAdminUsersSearch,
  component: withRouteSuspense(UsersPage),
});

const exportsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin/exports",
  validateSearch: sanitizeAdminOperationsSearch,
  component: withRouteSuspense(ExportsPage),
});

const studyClockRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin/study-clock",
  component: withRouteSuspense(StudyClockPage),
});


const routeTree = rootRoute.addChildren([
  loginRoute,
  changePasswordRoute,
  forgotPasswordRoute,
  resetPasswordRoute,
  dashboardRoute,
  progressRoute,
  tutorialEntryRoute,
  tutorialRoute,
  newCaseRoute,
  caseWorkflowRoute,
  taskRoute,
  adminRoute,
  adminProgressRoute,
  adminCasesRoute,
  usersRoute,
  exportsRoute,
  studyClockRoute,
]);

export const router = createRouter({
  routeTree,
});

export { AppShell } from "./app-shell/AppShell";

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
