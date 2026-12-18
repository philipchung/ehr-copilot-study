import { beforeEach, describe, expect, it } from "vitest";

import adminCasesRouteGolden from "./adminCasesRouteGolden.json";
import {
  buildAdminCasesBrowseSearch,
  buildAdminCasesLiveTaskSearch,
  buildAdminCasesPlannerSearch,
  buildAdminCasesSearchForRouteIntent,
  buildAdminCasesTaskDetailSearch,
  buildAdminReturnHref,
  canonicalizeAdminCasesRouteSearch,
  classifyAdminCasesRouteSearch,
  adminCasesExplorerSearch,
  adminTaskWorkspaceLiveSearch,
  adminTaskWorkspacePreviewSearch,
  loadAdminPagePlannerBlockSearchState,
  loadAdminPageSessionState,
  normalizeAdminCasesSearchState,
  resolveAdminAssignmentPlanSelection,
  saveAdminPageSessionState,
  sanitizeAdminCasesSearch,
} from "./searchState";
import { sanitizeAdminOperationsSearch } from "./operations";

type AdminCasesRouteGoldenCase = {
  name: string;
  expectedSearch: Record<string, string>;
};

function urlSearchFromCanonicalSearch(search: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(search)
      .filter(([key, value]) => !(key === "page" && value === 1))
      .map(([key, value]) => [key, String(value)]),
  );
}

describe("adminWorkspaceSearchState", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("ignores unknown task sort keys instead of normalizing them", () => {
    expect(sanitizeAdminCasesSearch({ sort_key: "legacy-task-sort" }).sort_key).toBeUndefined();
    expect(sanitizeAdminCasesSearch({ sort_key: "task_step" }).sort_key).toBeUndefined();
  });

  it("drops accepted version selection outside preview mode", () => {
    expect(
      sanitizeAdminCasesSearch({
        accepted_version_id: "accepted-version-3",
        mode: "live",
      }).accepted_version_id,
    ).toBeUndefined();
  });

  it("fails closed for legacy planner selections while current selections still work", () => {
    const invalidLegacySelection = sanitizeAdminCasesSearch({
      accepted_version_id: "accepted-version-3",
      mode: "preview",
      plan_selection: "server_default",
    });

    expect(
      normalizeAdminCasesSearchState(invalidLegacySelection),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "server_default",
    });
    expect(resolveAdminAssignmentPlanSelection(invalidLegacySelection)).toBeUndefined();

    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          accepted_version_id: "accepted-version-3",
          mode: "preview",
          plan_selection: "working_draft",
        }),
      ),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "working_draft",
    });

    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          accepted_version_id: "accepted-version-3",
          mode: "preview",
          plan_selection: "latest_saved",
        }),
      ),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "latest_saved",
    });

    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          accepted_version_id: "accepted-version-3",
          mode: "preview",
          plan_selection: "accepted_version",
        }),
      ),
    ).toEqual({
      accepted_version_id: "accepted-version-3",
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "accepted_version",
    });
  });

  it("keeps legacy snapshot_selection out of canonical planner route state", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          accepted_version_id: "accepted-version-3",
          mode: "preview",
          snapshot_selection: "latest_saved",
        }),
      ),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "working_draft",
    });

    expect(
      canonicalizeAdminCasesRouteSearch({
        block_id: "block-1",
        snapshot_selection: "latest_saved",
      }),
    ).toMatchObject({
      block_scope: "block",
      block_id: "block-1",
    });
    expect(
      canonicalizeAdminCasesRouteSearch({
        block_id: "block-1",
        snapshot_selection: "latest_saved",
      }),
    ).not.toHaveProperty("plan_selection");
    expect(classifyAdminCasesRouteSearch({ snapshot_selection: "latest_saved" })).toEqual({
      hasAny: false,
      hasCasesExplorer: false,
      hasFocus: false,
      hasPlanner: false,
      hasSort: false,
      hasSurface: false,
      hasTaskWorkspace: false,
    });
  });

  it("preserves malformed accepted-version planner selection instead of silently downgrading it", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          mode: "preview",
          plan_selection: "accepted_version",
          workspace: "planner",
        }),
      ),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "accepted_version",
    });
  });

  it("does not map legacy admin queue deep-links into canonical search state", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          adminQueue: "1",
        }),
      ),
    ).toEqual({});
    expect(classifyAdminCasesRouteSearch({ adminQueue: "1" })).toEqual({
      hasAny: false,
      hasCasesExplorer: false,
      hasFocus: false,
      hasPlanner: false,
      hasSort: false,
      hasSurface: false,
      hasTaskWorkspace: false,
    });
  });

  it("keeps canonical admin_queue deep-links working", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          admin_queue: "yes",
        }),
      ),
    ).toEqual({
      admin_queue: "yes",
      mode: "live",
      view: "task",
    });
  });

  it("drops generic status from live task search state without converting it", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          mode: "live",
          view: "task",
          status: "task_locked",
        }),
      ),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "task",
    });
  });

  it("drops broad-only legacy statuses from live task search state", () => {
    const sanitized = sanitizeAdminCasesSearch({
      mode: "live",
      view: "task",
      status: "unassigned",
    });

    expect(normalizeAdminCasesSearchState(sanitized)).toEqual({
      workspace: "browse",
      mode: "live",
      view: "task",
    });
    expect(adminTaskWorkspaceLiveSearch(sanitized)).not.toHaveProperty("status");
    expect(adminTaskWorkspaceLiveSearch(sanitized)).not.toHaveProperty("live_task_status");
  });

  it("keeps live A not-applicable case filtering but drops it for mutable evaluator roles", () => {
    const liveFilters = adminCasesExplorerSearch(
      sanitizeAdminCasesSearch({
        mode: "live",
        view: "cases",
        a_status: "not_applicable",
        b_status: "not_applicable",
        c_status: "not_applicable",
        d_status: "not_applicable",
      }),
    );

    expect(liveFilters).toEqual({
      a_status: "not_applicable",
    });
  });

  it("keeps broad status values for planner task search state", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          mode: "preview",
          view: "task",
          status: "unassigned",
        }),
      ),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      plan_selection: "working_draft",
      status: "unassigned",
    });
  });

  it("canonicalizes explicit block scope across Browse, Planner, and task links", () => {
    expect(
      buildAdminCasesBrowseSearch({
        view: "cases",
        blockScope: { kind: "phase", phase: "phase_2_active" },
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "phase",
      block_phase: "phase_2_active",
      page: 1,
    });

    expect(
      buildAdminCasesLiveTaskSearch({
        blockScope: { kind: "phase", phase: "phase_2_active" },
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "task",
      block_scope: "all",
      page: 1,
    });

    expect(
      buildAdminCasesPlannerSearch({
        blockId: "block-1",
        view: "cases",
        admin_queue: "yes",
      }),
    ).toMatchObject({
      workspace: "planner",
      mode: "preview",
      view: "task",
      block_scope: "block",
      block_id: "block-1",
      page: 1,
    });
  });

  it("preserves phase scope when Browse Case View is implied by the URL", () => {
    expect(
      sanitizeAdminCasesSearch({
        block_scope: "phase",
        block_phase: "phase_2_active",
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "phase",
      block_phase: "phase_2_active",
    });
  });

  it.each(adminCasesRouteGolden as unknown as AdminCasesRouteGoldenCase[])(
    "keeps backend notification route fixture canonical on the frontend: $name",
    ({ expectedSearch }) => {
      expect(
        urlSearchFromCanonicalSearch(
          normalizeAdminCasesSearchState(canonicalizeAdminCasesRouteSearch(expectedSearch)),
        ),
      ).toEqual(expectedSearch);
    },
  );

  it("scrubs live task filters when building Browse Case phase links", () => {
    expect(
      buildAdminCasesBrowseSearch({
        admin_queue: "yes",
        due_state: "overdue",
        view: "cases",
        blockScope: { kind: "phase", phase: "phase_2_active" },
      }),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "phase",
      block_phase: "phase_2_active",
      page: 1,
    });
  });

  it("keeps phase scope exclusive to Browse Case View route surfaces", () => {
    expect(
      buildAdminCasesBrowseSearch({
        view: "task",
        blockScope: { kind: "phase", phase: "phase_2_active" },
        due_state: "overdue",
      }),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "task",
      block_scope: "all",
      due_state: "overdue",
      page: 1,
    });

    expect(
      buildAdminCasesBrowseSearch({
        view: "matrix",
        blockScope: { kind: "phase", phase: "phase_2_active" },
      }),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "matrix",
      block_scope: "all",
      page: 1,
    });
  });

  it("uses explicit route intents to scrub unrelated surface filters", () => {
    expect(
      buildAdminCasesSearchForRouteIntent("browseCases", {
        admin_queue: "yes",
        due_state: "overdue",
        view: "task",
        blockScope: { kind: "phase", phase: "phase_2_active" },
      }),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "phase",
      block_phase: "phase_2_active",
      page: 1,
    });

    expect(
      buildAdminCasesSearchForRouteIntent("planner", {
        admin_queue: "yes",
        blockScope: { kind: "phase", phase: "phase_2_active" },
        change: "will_assign",
      }),
    ).toEqual({
      workspace: "planner",
      mode: "preview",
      view: "task",
      block_scope: "all",
      change: "will_assign",
      plan_selection: "working_draft",
      page: 1,
    });
  });

  it("omits case_id filters when building focused live task links", () => {
    expect(
      buildAdminCasesTaskDetailSearch({
        blockId: "block-1",
        caseId: "case-1",
        taskId: "task-1",
        role: "B",
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "task",
      block_scope: "block",
      block_id: "block-1",
      focus_case_id: "case-1",
      focus_task_id: "task-1",
      focus_role: "B",
    });
    expect(
      buildAdminCasesTaskDetailSearch({
        blockId: "block-1",
        caseId: "case-1",
        taskId: "task-1",
        role: "B",
      }),
    ).not.toHaveProperty("case_id");
  });

  it("does not classify case_id filters as focus state", () => {
    expect(classifyAdminCasesRouteSearch({ case_id: "case-1" })).toMatchObject({
      hasFocus: false,
      hasTaskWorkspace: true,
    });
  });

  it("preserves task completion state and Anes-A role filters for live task drill-downs", () => {
    expect(
      normalizeAdminCasesSearchState(
        sanitizeAdminCasesSearch({
          workspace: "browse",
          mode: "live",
          view: "task",
          role: "A",
          focus_role: "A",
          completion_state: "pending",
          rater_user_id: "rater-1",
          page: 3,
        }),
      ),
    ).toEqual({
      workspace: "browse",
      mode: "live",
      view: "task",
      role: "A",
      focus_role: "A",
      completion_state: "pending",
      rater_user_id: "rater-1",
      page: 3,
    });
  });

  it("drops invalid task completion state filters", () => {
    expect(
      sanitizeAdminCasesSearch({
        completion_state: "archived",
      }).completion_state,
    ).toBeUndefined();
  });

  it("keeps completion filters live-only and planner subset/specialty filters preview-only", () => {
    const search = sanitizeAdminCasesSearch({
      workspace: "planner",
      mode: "preview",
      view: "task",
      completion_state: "completed",
      specialty: "General Surgery",
      subset_state: "yes",
    });

    expect(adminTaskWorkspaceLiveSearch(search)).toMatchObject({
      completion_state: "completed",
    });
    expect(adminTaskWorkspacePreviewSearch(search)).toMatchObject({
      specialty: "General Surgery",
      subset_state: "yes",
    });
    expect(adminTaskWorkspacePreviewSearch(search)).not.toHaveProperty(
      "completion_state",
    );
  });

  it("strips focused slice state before persisting the admin cases session", () => {
    saveAdminPageSessionState(
      "cases",
      sanitizeAdminCasesSearch({
        accepted_version_id: "accepted-version-3",
        search: "CABG",
        page: 3,
        focus_case_id: "CASE-001",
        focus_role: "B",
        focus_task_id: "TASK-001",
        focus_rater_user_id: "user-1",
      }),
    );

    expect(loadAdminPageSessionState("cases")).toMatchObject({
      search: "CABG",
    });
    expect(window.sessionStorage.getItem("study-app:admin-workspace:v10:cases")).toContain(
      "\"version\":10",
    );
    expect(window.sessionStorage.getItem("study-app:admin-workspace:v10:cases")).toContain(
      "\"search\":\"CABG\"",
    );
    expect(
      window.sessionStorage.getItem("study-app:admin-workspace:v10:cases"),
    ).not.toContain("accepted-version-3");
  });

  it("persists assignment plan selection by block in the v10 session model", () => {
    saveAdminPageSessionState(
      "cases",
      sanitizeAdminCasesSearch({
        block_id: "block-1",
        change: "will_assign",
        mode: "preview",
        plan_selection: "accepted_version",
        accepted_version_id: "accepted-version-3",
        view: "matrix",
        workspace: "planner",
      }),
    );

    saveAdminPageSessionState(
      "cases",
      sanitizeAdminCasesSearch({
        block_id: "block-2",
        mode: "preview",
        plan_selection: "latest_saved",
        workspace: "planner",
      }),
    );

    expect(loadAdminPagePlannerBlockSearchState("cases", "block-1")).toMatchObject({
      accepted_version_id: "accepted-version-3",
      plan_selection: "accepted_version",
      view: "matrix",
    });
    expect(loadAdminPagePlannerBlockSearchState("cases", "block-2")).toMatchObject({
      plan_selection: "latest_saved",
    });
    expect(loadAdminPageSessionState("cases")).toMatchObject({
      plan_selection: "latest_saved",
      view: "task",
    });
    expect(window.sessionStorage.getItem("study-app:admin-workspace:v10:cases")).toContain(
      "\"planSelection\":\"latest_saved\"",
    );
    expect(window.sessionStorage.getItem("study-app:admin-workspace:v10:cases")).toContain(
      "\"planner\"",
    );
    expect(window.sessionStorage.getItem("study-app:admin-workspace:v10:cases")).not.toContain(
      "\"plannerByBlock\"",
    );
  });

  it("does not restore legacy server_default planner block selections", () => {
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v10:cases",
      JSON.stringify({
        browse: {
          casesFilters: {},
          liveTaskFilters: {},
        },
        planner: {
          byBlock: {
            "legacy-block": {
              planSelection: "server_default",
              previewTaskFilters: {
                change: "will_assign",
              },
              view: "task",
            },
            "current-block": {
              planSelection: "latest_saved",
              previewTaskFilters: {
                change: "will_release",
              },
              view: "task",
            },
          },
          selectedBlockId: "current-block",
        },
        shell: {
          blockScope: { kind: "block", blockId: "current-block" },
          view: "task",
          workspace: "planner",
        },
        version: 10,
      }),
    );

    expect(loadAdminPagePlannerBlockSearchState("cases", "legacy-block")).toBeNull();
    expect(loadAdminPagePlannerBlockSearchState("cases", "current-block")).toMatchObject({
      change: "will_release",
      plan_selection: "latest_saved",
    });
  });

  it("restores a block-scoped Browse cases session as the cases view", () => {
    saveAdminPageSessionState(
      "cases",
      sanitizeAdminCasesSearch({
        block_id: "block-1",
        block_scope: "block",
        mode: "live",
        view: "cases",
        workspace: "browse",
      }),
    );

    expect(loadAdminPageSessionState("cases")).toMatchObject({
      block_id: "block-1",
      block_scope: "block",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
  });

  it("canonicalizes unsupported v10 shell scope when restoring Browse task state", () => {
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v10:cases",
      JSON.stringify({
        browse: {
          casesFilters: {
            search: "CABG",
          },
          liveTaskFilters: {
            due_state: "overdue",
            live_task_status: "task_assigned",
            role: "B",
            status: "task_locked",
          },
        },
        planner: {
          byBlock: {},
        },
        shell: {
          blockScope: { kind: "phase", phase: "phase_2_active" },
          view: "task",
          workspace: "browse",
        },
        version: 10,
      }),
    );

    expect(loadAdminPageSessionState("cases")).toEqual({
      workspace: "browse",
      mode: "live",
      view: "task",
      block_scope: "all",
      due_state: "overdue",
      live_task_status: "task_assigned",
      role: "B",
      page: 1,
    });
  });

  it("ignores admin workspace sessions older than v10", () => {
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v9:cases",
      JSON.stringify({
        browse: {
          casesFilters: {
            search: "legacy-v9",
          },
          liveTaskFilters: {},
        },
        planner: {
          byBlock: {},
        },
        shell: {
          blockScope: { kind: "all" },
          view: "cases",
          workspace: "browse",
        },
        version: 8,
      }),
    );
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v6:cases",
      JSON.stringify({
        plannerByBlock: {
          "block-1": {
            accepted_version_id: "accepted-version-4",
            plan_selection: "accepted_version",
            preview_task_workspace: {
              change: "will_assign",
            },
            view: "matrix",
          },
        },
        shell: {
          block_id: "block-1",
          mode: "preview",
          view: "matrix",
          workspace: "planner",
        },
        version: 6,
      }),
    );
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v5:cases",
      JSON.stringify({
        accepted_version_id: "accepted-version-2",
        block_id: "preview-block",
        mode: "preview",
        workspace: "planner",
      }),
    );

    expect(loadAdminPageSessionState("cases")).toBeNull();
  });

  it("serializes only normalized query values into return hrefs", () => {
    expect(
      buildAdminReturnHref("/admin/cases", {
        search: "CABG",
        page: 2,
        focus_case_id: undefined,
      }),
    ).toBe(
      "/admin/cases?workspace=browse&view=cases&mode=live&block_scope=all&search=CABG&page=2",
    );
  });

  it("keeps partial admin cases return hrefs partial", () => {
    expect(
      buildAdminReturnHref("/admin/cases", {
        focus_case_id: "CASE-001",
      }),
    ).toBe("/admin/cases?focus_case_id=CASE-001");
  });

  it("infers Planner from planner-only route params", () => {
    expect(
      canonicalizeAdminCasesRouteSearch({
        block_id: "block-1",
        plan_selection: "latest_saved",
      }),
    ).toMatchObject({
      workspace: "planner",
      mode: "preview",
      view: "task",
      block_scope: "block",
      block_id: "block-1",
      plan_selection: "latest_saved",
    });

    expect(
      canonicalizeAdminCasesRouteSearch({
        block_id: "block-1",
        accepted_version_id: "accepted-version-1",
      }),
    ).toMatchObject({
      workspace: "planner",
      mode: "preview",
      view: "task",
      block_scope: "block",
      block_id: "block-1",
      plan_selection: "working_draft",
    });
  });

  it("keeps sort-only route intent deterministic", () => {
    expect(
      canonicalizeAdminCasesRouteSearch({
        sort_direction: "asc",
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "all",
      sort_direction: "asc",
    });

    expect(
      canonicalizeAdminCasesRouteSearch({
        sort_key: "due_at",
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "task",
      block_scope: "all",
      sort_key: "due_at",
    });

    expect(
      canonicalizeAdminCasesRouteSearch({
        sort_key: "case_id",
      }),
    ).toMatchObject({
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "all",
      sort_key: "case_id",
    });
  });

  it("does not read stale v3 admin workspace session state", () => {
    window.sessionStorage.setItem(
      "study-app:admin-workspace:v3:cases",
      JSON.stringify({ search: "legacy" }),
    );

    expect(loadAdminPageSessionState("cases")).toBeNull();
  });

  it("maps legacy export filters into the unified operations search state", () => {
    expect(
      sanitizeAdminOperationsSearch({
        export_type: "pg_dump_backup",
        status: "failed",
        page: 2,
      }),
    ).toEqual({
      job_type: "pg_dump_backup",
      status: "failed",
      page: 2,
    });
  });

  it("drops conflicting legacy export and job filters for operations", () => {
    expect(
      sanitizeAdminOperationsSearch({
        export_type: "pg_dump_backup",
        job_type: "manual_exports",
        job_status: "pending",
      }),
    ).toEqual({});
  });

  it("preserves the unified operations search keys", () => {
    expect(
      sanitizeAdminOperationsSearch({
        job_type: "manual_exports",
        status: "pending",
        source: "manual",
        search: "manual",
        page: 3,
        focus_row: "job-1",
        settings: "operations",
      }),
    ).toEqual({
      job_type: "manual_exports",
      status: "pending",
      source: "manual",
      search: "manual",
      page: 3,
      focus_row: "job-1",
      settings: "operations",
    });
  });

  it("maps legacy intake-default operations links to the operations settings drawer", () => {
    expect(
      sanitizeAdminOperationsSearch({
        settings: "intake-defaults",
      }),
    ).toEqual({
      settings: "operations",
    });
  });

  it("prefers canonical operations keys when mixed with stale legacy keys", () => {
    expect(
      sanitizeAdminOperationsSearch({
        job_type: "manual_exports",
        status: "pending",
        source: "manual",
        search: "manual",
        page: 3,
        focus_row: "job-1",
        kind: "export_run",
        operation_type: "pg_dump_backup",
        export_type: "pg_dump_backup",
        job_status: "failed",
        focus_kind: "export_run",
        focus_id: "export-1",
      }),
    ).toEqual({
      job_type: "manual_exports",
      status: "pending",
      source: "manual",
      search: "manual",
      page: 3,
      focus_row: "job-1",
    });
  });

  it("maps legacy focused row state into focus_row", () => {
    expect(
      sanitizeAdminOperationsSearch({
        focus_kind: "export_run",
        focus_id: "export-1",
      }),
    ).toEqual({
      focus_row: "export-1",
    });
  });

  it("treats standalone status as a unified operations filter", () => {
    expect(
      sanitizeAdminOperationsSearch({
        status: "failed",
      }),
    ).toEqual({
      status: "failed",
    });
  });
});
