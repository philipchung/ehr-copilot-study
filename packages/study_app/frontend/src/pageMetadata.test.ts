import { describe, expect, it } from "vitest";

import { caseWorkflowBreadcrumbs, taskBreadcrumbs } from "./pageMetadata";

describe("pageMetadata workflow breadcrumbs", () => {
  it("keeps admin case breadcrumbs pointed at the case workflow route", () => {
    expect(
      caseWorkflowBreadcrumbs({
        caseItem: {
          case_display_name: "CASE-1001",
          case_id: "CASE-1001",
          subset_selected: false,
        } as never,
        persona: "admin",
        origin: "cases",
        activeView: "manual_chart_review",
        readOnly: false,
        returnHref: "/admin/cases?view=task",
      }),
    ).toEqual([
      { label: "Admin Dashboard", href: "/admin" },
      { label: "Cases", href: "/admin/cases?view=task" },
      {
        label: "CASE-1001",
        href: "/cases/CASE-1001?origin=cases&persona=admin&return_href=%2Fadmin%2Fcases%3Fview%3Dtask",
      },
      { label: "Anes-A Manual Chart Review & Plan" },
    ]);
  });

  it("keeps admin task breadcrumbs pointed at the case workflow route", () => {
    expect(
      taskBreadcrumbs({
        context: {
          case: {
            case_display_name: "CASE-1002",
            case_id: "CASE-1002",
          },
          task: {
            role: "B",
          },
        } as never,
        persona: "admin",
        origin: "users",
        readOnly: false,
        returnHref: "/admin/users?search=alex",
      }),
    ).toEqual([
      { label: "Admin Dashboard", href: "/admin" },
      { label: "Users", href: "/admin/users?search=alex" },
      {
        label: "CASE-1002",
        href: "/cases/CASE-1002?origin=users&persona=admin&return_href=%2Fadmin%2Fusers%3Fsearch%3Dalex",
      },
      { label: "Anes-B Evaluation" },
    ]);
  });

  it("drops unsafe admin workflow return hrefs from breadcrumbs", () => {
    expect(
      caseWorkflowBreadcrumbs({
        caseItem: {
          case_display_name: "CASE-1003",
          case_id: "CASE-1003",
          subset_selected: false,
        } as never,
        persona: "admin",
        origin: "users",
        activeView: "manual_chart_review",
        readOnly: false,
        returnHref: "/admin/cases?view=task",
      }),
    ).toEqual([
      { label: "Admin Dashboard", href: "/admin" },
      { label: "Users", href: "/admin/users" },
      {
        label: "CASE-1003",
        href: "/cases/CASE-1003?origin=users&persona=admin",
      },
      { label: "Anes-A Manual Chart Review & Plan" },
    ]);
  });
});
