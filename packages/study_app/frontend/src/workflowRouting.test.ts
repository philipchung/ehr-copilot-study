import { describe, expect, it } from "vitest";

import {
  buildWorkflowCaseHref,
  buildWorkflowSearch,
  buildWorkflowViewSearch,
  sanitizeWorkflowReturnHref,
  workflowHomePath,
  workflowOriginFallbackHref,
  workflowRouteOwner,
} from "./workflowRouting";
import {
  normalizeWorkflowView,
  sanitizeCaseWorkflowSearch,
  sanitizeTaskWorkflowSearch,
} from "./workflowViews";

describe("workflowRouting", () => {
  it("builds workflow route search state from the current route state", () => {
    expect(
      buildWorkflowViewSearch(
        {
          origin: "cases",
          persona: "admin",
          return_href: "/admin/cases?view=task",
        },
        "submitted",
      ),
    ).toEqual({
      origin: "cases",
      persona: "admin",
      return_href: "/admin/cases?view=task",
      view: "submitted",
    });
  });

  it("resolves workflow route ownership from persona or the active app mode", () => {
    expect(workflowRouteOwner({ persona: "admin" }, "rater")).toBe("admin");
    expect(workflowRouteOwner({}, "admin")).toBe("admin");
    expect(workflowRouteOwner({}, null)).toBe("rater");
  });

  it("preserves admin case return targets and origin fallbacks", () => {
    expect(
      buildWorkflowCaseHref({
        caseId: "CASE-1001",
        persona: "admin",
        origin: "cases",
      }),
    ).toBe("/cases/CASE-1001?origin=cases&persona=admin");
    expect(
      buildWorkflowCaseHref({
        caseId: "CASE-1001",
        persona: "admin",
        origin: "users",
        returnHref: "/admin/users?search=alex",
      }),
    ).toBe(
      "/cases/CASE-1001?origin=users&persona=admin&return_href=%2Fadmin%2Fusers%3Fsearch%3Dalex",
    );
    expect(workflowOriginFallbackHref({ origin: "operations" })).toBe("/admin/exports");
  });

  it("returns the correct workflow home path and omits undefined search state", () => {
    expect(workflowHomePath("admin")).toBe("/admin");
    expect(workflowHomePath("rater")).toBe("/");
    expect(buildWorkflowSearch({ persona: "rater" })).toEqual({ persona: "rater" });
  });

  it("sanitizes workflow return hrefs by same-origin admin origin allowlist", () => {
    expect(
      sanitizeWorkflowReturnHref({
        origin: "cases",
        persona: "admin",
        returnHref: `${window.location.origin}/admin/cases?view=task#row`,
      }),
    ).toBe("/admin/cases?view=task#row");
    expect(
      sanitizeWorkflowReturnHref({
        origin: "users",
        persona: "admin",
        returnHref: "/admin/cases?view=task",
      }),
    ).toBeUndefined();
    expect(
      sanitizeWorkflowReturnHref({
        origin: "cases",
        persona: "admin",
        returnHref: "https://example.test/admin/cases",
      }),
    ).toBeUndefined();
    expect(
      buildWorkflowSearch({
        origin: "operations",
        persona: "admin",
        returnHref: "javascript:alert(1)",
      }),
    ).toEqual({ origin: "operations", persona: "admin" });
  });

  it("sanitizes return hrefs while parsing workflow route search", () => {
    expect(
      sanitizeCaseWorkflowSearch({
        origin: "users",
        persona: "admin",
        return_href: "/admin/users?search=alex",
      }),
    ).toEqual({
      origin: "users",
      persona: "admin",
      return_href: "/admin/users?search=alex",
      view: undefined,
    });
    expect(
      sanitizeTaskWorkflowSearch({
        origin: "operations",
        persona: "admin",
        return_href: "/admin/users?search=alex",
      }),
    ).toEqual({
      origin: "operations",
      persona: "admin",
      return_href: undefined,
      view: undefined,
    });
  });

  it("normalizes unavailable case workflow deep links to the latest visible step", () => {
    expect(
      normalizeWorkflowView("utility_questionnaire", [
        {
          can_view: true,
          is_current: false,
          key: "manual_chart_review",
        },
        {
          can_view: true,
          is_current: true,
          key: "chat_ehr_chart_review",
        },
      ]),
    ).toBe("chat_ehr_chart_review");
  });
});
