import { describe, expect, it } from "vitest";

const sources = import.meta.glob<string>("./**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});

function read(relativePath: string) {
  const source = sources[`./${relativePath}`];
  if (typeof source !== "string") {
    throw new Error(`Missing source for ${relativePath}`);
  }
  return source;
}

describe("frontend architecture", () => {
  it("keeps production code off the deprecated studyApi barrel", () => {
    const offenders = [
      "api/queryInvalidation.ts",
      "components/progress/PersonalGoalsPanel.tsx",
      "components/progress/StudyProgressPanels.tsx",
      "hooks/useDraftSync.ts",
      "hooks/useSession.ts",
      "hooks/useTaskTimer.ts",
      "pageMetadata.ts",
      "pageUtils.ts",
      "pages/admin/AdminDashboardPage.tsx",
      "pages/admin/AdminProgressPage.tsx",
      "pages/admin/StudyClockPage.tsx",
      "pages/admin/UsersPage.tsx",
      "pages/admin/adminPageHelpers.tsx",
      "pages/admin/cases/useAdminCasesExplorer.ts",
      "pages/admin/runtimeSettingsHelpers.ts",
      "pages/admin/task-workspace/useAdminTaskWorkspaceQueries.ts",
      "pages/admin/useAdminCasesPlannerWorkspace.ts",
      "pages/admin/useAdminCasesWorkspace.ts",
      "pages/tutorial/preview/DashboardTutorialPreview.tsx",
      "pages/workflows/DashboardPage.tsx",
      "pages/workflows/NewCasePage.tsx",
      "pages/workflows/TaskDetailPage.tsx",
    ].filter((file) => read(file).includes("api/studyApi"));

    expect(offenders).toEqual([]);
  });

  it("keeps generic routing and cache modules independent from admin page-state helpers", () => {
    const offenders = [
      "api/queryKeys.ts",
      "tutorialGuidance.ts",
      "workflowViews.ts",
    ].filter((file) => read(file).includes("pages/admin/workspace"));

    expect(offenders).toEqual([]);
  });
});
