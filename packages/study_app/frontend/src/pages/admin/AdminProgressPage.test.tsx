import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import { createTestQueryClient } from "../../test/queryClient";
import { AdminProgressPage } from "./AdminProgressPage";

const getRuntimeSettingsMock = vi.fn();
const getStudyProgressOverviewMock = vi.fn();
const getCompletedCasesByRaterMock = vi.fn();
const getPendingCasesByRaterMock = vi.fn();
const listUsersMock = vi.fn();
const navigateMock = vi.fn();
const updateRuntimeSettingsMock = vi.fn();
const useProtectedPageMock = vi.fn();
const toastSuccessMock = vi.fn();
const toastErrorMock = vi.fn();
let currentRouteSearch: Record<string, unknown> = {};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useSearch: () => currentRouteSearch,
}));

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    getCompletedCasesByRater: (...args: unknown[]) => getCompletedCasesByRaterMock(...args),
    getPendingCasesByRater: (...args: unknown[]) => getPendingCasesByRaterMock(...args),
    getRuntimeSettings: (...args: unknown[]) => getRuntimeSettingsMock(...args),
    getStudyProgressOverview: (...args: unknown[]) => getStudyProgressOverviewMock(...args),
    listUsers: (...args: unknown[]) => listUsersMock(...args),
    updateRuntimeSettings: (...args: unknown[]) => updateRuntimeSettingsMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../hooks/usePersistentLocalState", () => ({
  usePersistentLocalState: <TValue,>(_storageKey: string, initializer: () => TValue) => [
    typeof initializer === "function" ? true : initializer,
    vi.fn(),
  ],
}));

vi.mock("../../components/common/ToastProvider", () => ({
  useToast: () => ({
    success: toastSuccessMock,
    error: toastErrorMock,
    info: vi.fn(),
  }),
}));

vi.mock("../../components/common/PageScaffold", () => ({
  ActionButton: (props: { label: string; onClick?: () => void; disabled?: boolean }) => (
    <button type="button" disabled={props.disabled} onClick={() => props.onClick?.()}>
      {props.label}
    </button>
  ),
  ErrorState: (props: { message: string }) => <div>{props.message}</div>,
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
  PageLayout: (props: { children?: ReactNode; title: string }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

vi.mock("../../components/admin/AdminChrome", () => ({
  AdminSideDrawer: (props: { children?: ReactNode; title: string; open: boolean }) =>
    props.open ? <aside aria-label={props.title}>{props.children}</aside> : null,
  AdminDrawerSection: (props: { children?: ReactNode; title: string; description?: string }) => (
    <section aria-label={props.title}>
      <h2>{props.title}</h2>
      {props.description ? <p>{props.description}</p> : null}
      {props.children}
    </section>
  ),
}));

vi.mock("../../components/progress/ProgressPanelCard", () => ({
  ProgressPanelCard: (props: { children?: ReactNode; title: string }) => (
    <section aria-label={props.title}>{props.children}</section>
  ),
}));

vi.mock("../../components/progress/StudyProgressPanels", () => ({
  StudyProgressPanels: () => <div>Study progress panels</div>,
}));

function createQueryClient() {
  return createTestQueryClient();
}

function buildRuntimeSettingsResponse() {
  return {
    operations: [],
    settings: {
      auto_nightly_exports_enabled: true,
      auto_overdue_scan_enabled: true,
      auto_pg_dump_enabled: true,
      auto_rater_status_emails_enabled: false,
      study_goal_email_notifications_enabled: true,
      anes_a_goal_pause_goal_cases: null,
      backup_dir: null,
      component_1_goal_cases: 250,
      component_2_goal_cases: 60,
      component_3_goal_cases: 60,
      component_4_goal_cases: 60,
      csv_export_enabled: true,
      effective_backup_dir: "/tmp/backups",
      effective_primary_export_dir: "/tmp/exports",
      effective_secondary_backup_dir: null,
      effective_secondary_export_dir: null,
      id: "00000000-0000-0000-0000-000000000001",
      json_export_enabled: true,
      jsonl_export_enabled: true,
      nightly_exports_time_local: "02:00",
      nightly_pg_dump_time_local: "02:15",
      overdue_scan_interval_minutes: 60,
      parquet_export_enabled: true,
      personal_goal_anes_a_cases: 8,
      personal_goal_anes_b_cases: 8,
      personal_goal_anes_c_cases: 2,
      personal_goal_anes_d_cases: 2,
      pg_dump_enabled: true,
      primary_export_dir: null,
      rater_correction_open_enabled: false,
      rater_correction_ui_enabled: false,
      scheduler_enabled: true,
      secondary_backup_dir: null,
      secondary_export_dir: null,
      updated_at: "2030-05-01T12:00:00Z",
    },
  };
}

function buildLegacyRuntimeSettingsResponseWithoutPersonalGoals() {
  const response = buildRuntimeSettingsResponse();
  return {
    ...response,
    settings: {
      ...response.settings,
      personal_goal_anes_a_cases: undefined,
      personal_goal_anes_b_cases: undefined,
      personal_goal_anes_c_cases: undefined,
      personal_goal_anes_d_cases: undefined,
    },
  };
}

function renderPage() {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <AdminProgressPage />
    </QueryClientProvider>,
  );
}

describe("AdminProgressPage", () => {

  beforeEach(() => {
    vi.clearAllMocks();
    currentRouteSearch = {};
    useProtectedPageMock.mockReturnValue({
      isLoading: false,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      hasRequiredRole: true,
      refetch: vi.fn(),
    });
    getStudyProgressOverviewMock.mockResolvedValue({});
    getCompletedCasesByRaterMock.mockResolvedValue({ rows: [] });
    getPendingCasesByRaterMock.mockResolvedValue({ rows: [] });
    getRuntimeSettingsMock.mockResolvedValue(buildRuntimeSettingsResponse());
    listUsersMock.mockResolvedValue([]);
    updateRuntimeSettingsMock.mockImplementation(async (payload: Record<string, unknown>) => ({
      ...buildRuntimeSettingsResponse(),
      settings: {
        ...buildRuntimeSettingsResponse().settings,
        ...payload,
      },
    }));
  });

  it("falls back to default personal goals when runtime settings omit the new fields", async () => {
    getRuntimeSettingsMock.mockResolvedValue(buildLegacyRuntimeSettingsResponseWithoutPersonalGoals());

    renderPage();

    const personalGoalSection = await screen.findByRole("region", { name: "Personal Goal" });
    expect(
      within(personalGoalSection)
        .getAllByRole("spinbutton")
        .map((input) => (input as HTMLInputElement).value),
    ).toEqual(["8", "8", "2", "2"]);
  });

  it("renders the completed cases by rater table", async () => {
    currentRouteSearch = { view: "completed" };
    getCompletedCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-1",
          username: "rater1",
          display_name: "Rater One",
          anes_a_completed_case_count: 1,
          anes_b_completed_case_count: 2,
          anes_c_completed_case_count: 0,
          anes_d_completed_case_count: 1,
          total_completed_case_count: 4,
        },
      ],
    });

    renderPage();

    const table = await screen.findByRole("table");
    expect(within(table).getByText("Rater One")).toBeInTheDocument();
    expect(within(table).getByText("rater1")).toBeInTheDocument();
    expect(within(table).getByText("4")).toBeInTheDocument();
  });

  it("drills from a completed rater row to all completed tasks for that rater", async () => {
    currentRouteSearch = { view: "completed" };
    getCompletedCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-1",
          username: "rater1",
          display_name: "Rater One",
          anes_a_completed_case_count: 1,
          anes_b_completed_case_count: 2,
          anes_c_completed_case_count: 0,
          anes_d_completed_case_count: 1,
          total_completed_case_count: 4,
        },
      ],
    });

    renderPage();

    fireEvent.click(
      (await screen.findAllByRole("button", { name: "View all completed tasks for Rater One" }))[0],
    );

    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: {
        workspace: "browse",
        mode: "live",
        view: "task",
        block_scope: "all",
        rater_user_id: "rater-1",
        completion_state: "completed",
        page: 1,
      },
    });
  });

  it("drills from a completed role count to matching completed tasks", async () => {
    currentRouteSearch = { view: "completed" };
    getCompletedCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-1",
          username: "rater1",
          display_name: "Rater One",
          anes_a_completed_case_count: 1,
          anes_b_completed_case_count: 2,
          anes_c_completed_case_count: 0,
          anes_d_completed_case_count: 1,
          total_completed_case_count: 4,
        },
      ],
    });

    renderPage();

    fireEvent.click(
      await screen.findByRole("button", {
        name: "View completed Anes-B tasks for Rater One",
      }),
    );

    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: {
        workspace: "browse",
        mode: "live",
        view: "task",
        block_scope: "all",
        rater_user_id: "rater-1",
        role: "B",
        completion_state: "completed",
        page: 1,
      },
    });
    expect(
      screen.queryByRole("button", {
        name: "View completed Anes-C tasks for Rater One",
      }),
    ).not.toBeInTheDocument();
  });

  it("renders the pending cases by rater table", async () => {
    currentRouteSearch = { view: "pending" };
    getPendingCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-2",
          username: "rater2",
          display_name: "Rater Two",
          anes_a_pending_case_count: 0,
          anes_b_pending_case_count: 1,
          anes_c_pending_case_count: 3,
          anes_d_pending_case_count: 0,
          total_pending_case_count: 4,
        },
      ],
    });

    renderPage();

    const table = await screen.findByRole("table");
    expect(within(table).getByText("Rater Two")).toBeInTheDocument();
    expect(within(table).getByText("rater2")).toBeInTheDocument();
    expect(within(table).getByText("4")).toBeInTheDocument();
  });

  it("drills from a pending rater row to all pending tasks for that rater", async () => {
    currentRouteSearch = { view: "pending" };
    getPendingCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-2",
          username: "rater2",
          display_name: "Rater Two",
          anes_a_pending_case_count: 0,
          anes_b_pending_case_count: 1,
          anes_c_pending_case_count: 3,
          anes_d_pending_case_count: 0,
          total_pending_case_count: 4,
        },
      ],
    });

    renderPage();

    fireEvent.click(
      (await screen.findAllByRole("button", { name: "View all pending tasks for Rater Two" }))[0],
    );

    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: {
        workspace: "browse",
        mode: "live",
        view: "task",
        block_scope: "all",
        rater_user_id: "rater-2",
        completion_state: "pending",
        page: 1,
      },
    });
  });

  it("drills from a pending role count to matching pending tasks", async () => {
    currentRouteSearch = { view: "pending" };
    getPendingCasesByRaterMock.mockResolvedValue({
      rows: [
        {
          user_id: "rater-2",
          username: "rater2",
          display_name: "Rater Two",
          anes_a_pending_case_count: 0,
          anes_b_pending_case_count: 1,
          anes_c_pending_case_count: 3,
          anes_d_pending_case_count: 0,
          total_pending_case_count: 4,
        },
      ],
    });

    renderPage();

    fireEvent.click(
      await screen.findByRole("button", {
        name: "View pending Anes-C tasks for Rater Two",
      }),
    );

    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: {
        workspace: "browse",
        mode: "live",
        view: "task",
        block_scope: "all",
        rater_user_id: "rater-2",
        role: "C",
        completion_state: "pending",
        page: 1,
      },
    });
    expect(
      screen.queryByRole("button", {
        name: "View pending Anes-A tasks for Rater Two",
      }),
    ).not.toBeInTheDocument();
  });

  it("stores progress subview selection in route search", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Completed" }));
    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/progress",
      search: { view: "completed" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Pending" }));
    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/progress",
      search: { view: "pending" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/progress",
      search: {},
    });
  });

  it("saves study component goals independently and preserves unsaved personal goal drafts", async () => {
    renderPage();

    const studyGoalSection = await screen.findByRole("region", {
      name: "Study Component Goals",
    });
    const personalGoalSection = screen.getByRole("region", { name: "Personal Goal" });

    fireEvent.change(within(studyGoalSection).getByLabelText("Component 1 goal"), {
      target: { value: "300" },
    });
    fireEvent.change(within(personalGoalSection).getByLabelText("Anes-A goal"), {
      target: { value: "99" },
    });
    fireEvent.click(
      within(studyGoalSection).getByRole("button", { name: "Save study goals" }),
    );

    await waitFor(() =>
      expect(updateRuntimeSettingsMock).toHaveBeenCalledWith({
        component_1_goal_cases: 300,
        component_2_goal_cases: 60,
        component_3_goal_cases: 60,
        component_4_goal_cases: 60,
        expected_updated_at: "2030-05-01T12:00:00Z",
        reason: "progress_study_component_goal_update",
      }),
    );
    expect(toastSuccessMock).toHaveBeenCalledWith("Study component goals saved.");
    expect(within(personalGoalSection).getByDisplayValue("99")).toBeInTheDocument();
  });

  it("surfaces the explicit intake resume after increasing a goal that paused accrual", async () => {
    updateRuntimeSettingsMock.mockImplementation(async (payload: Record<string, unknown>) => ({
      ...buildRuntimeSettingsResponse(),
      settings: {
        ...buildRuntimeSettingsResponse().settings,
        ...payload,
        anes_a_goal_pause_goal_cases: 250,
      },
    }));
    renderPage();

    const studyGoalSection = await screen.findByRole("region", {
      name: "Study Component Goals",
    });
    fireEvent.change(within(studyGoalSection).getByLabelText("Component 1 goal"), {
      target: { value: "300" },
    });
    fireEvent.click(
      within(studyGoalSection).getByRole("button", { name: "Save study goals" }),
    );

    expect(
      await within(studyGoalSection).findByText(
        "Anes-A intake remains paused after this goal increase and requires an explicit admin resume.",
      ),
    ).toBeInTheDocument();
    fireEvent.click(
      within(studyGoalSection).getByRole("button", { name: "Open Admin Dashboard" }),
    );
    expect(navigateMock).toHaveBeenCalledWith({ to: "/admin" });
  });

  it("allows personal goals to save 0 as disabled and only patches personal goal fields", async () => {
    renderPage();

    const personalGoalSection = await screen.findByRole("region", { name: "Personal Goal" });
    fireEvent.change(within(personalGoalSection).getByLabelText("Anes-B goal"), {
      target: { value: "0" },
    });
    fireEvent.click(
      within(personalGoalSection).getByRole("button", { name: "Save personal goals" }),
    );

    await waitFor(() =>
      expect(updateRuntimeSettingsMock).toHaveBeenCalledWith({
        personal_goal_anes_a_cases: 8,
        personal_goal_anes_b_cases: 0,
        personal_goal_anes_c_cases: 2,
        personal_goal_anes_d_cases: 2,
        expected_updated_at: "2030-05-01T12:00:00Z",
        reason: "progress_personal_goal_update",
      }),
    );
    expect(toastSuccessMock).toHaveBeenCalledWith("Personal goals saved.");
  });

  it("blocks invalid study goal values locally before making a request", async () => {
    renderPage();

    const studyGoalSection = await screen.findByRole("region", {
      name: "Study Component Goals",
    });
    fireEvent.change(within(studyGoalSection).getByLabelText("Component 2 goal"), {
      target: { value: "0" },
    });
    fireEvent.click(
      within(studyGoalSection).getByRole("button", { name: "Save study goals" }),
    );

    expect(updateRuntimeSettingsMock).not.toHaveBeenCalled();
    expect(screen.getByText("Component 2 goal must be 1 or greater.")).toBeInTheDocument();
  });

  it("surfaces server validation errors on the matching personal goal field", async () => {
    updateRuntimeSettingsMock.mockRejectedValue(
      new ApiError(422, "body.personal_goal_anes_b_cases: Input should be greater than or equal to 0", {
        detail: [
          {
            loc: ["body", "personal_goal_anes_b_cases"],
            msg: "Input should be greater than or equal to 0",
          },
        ],
      }),
    );

    renderPage();

    const personalGoalSection = await screen.findByRole("region", { name: "Personal Goal" });
    fireEvent.change(within(personalGoalSection).getByLabelText("Anes-B goal"), {
      target: { value: "5" },
    });
    fireEvent.click(
      within(personalGoalSection).getByRole("button", { name: "Save personal goals" }),
    );

    expect(
      await within(personalGoalSection).findByText("Anes-B goal must be greater than or equal to 0"),
    ).toBeInTheDocument();
  });

  it("shows a targeted restart message when the backend still validates disabled personal goals as >= 1", async () => {
    updateRuntimeSettingsMock.mockRejectedValue(
      new ApiError(422, "body.personal_goal_anes_b_cases: Input should be greater than or equal to 1", {
        detail: [
          {
            loc: ["body", "personal_goal_anes_b_cases"],
            msg: "Input should be greater than or equal to 1",
          },
        ],
      }),
    );

    renderPage();

    const personalGoalSection = await screen.findByRole("region", { name: "Personal Goal" });
    fireEvent.change(within(personalGoalSection).getByLabelText("Anes-B goal"), {
      target: { value: "0" },
    });
    fireEvent.click(
      within(personalGoalSection).getByRole("button", { name: "Save personal goals" }),
    );

    expect(
      await within(personalGoalSection).findByText(
        "Backend is running older code. Restart the API to enable Personal Goal = 0.",
      ),
    ).toBeInTheDocument();
    expect(
      within(personalGoalSection).queryByText("Anes-B goal must be greater than or equal to 1"),
    ).not.toBeInTheDocument();
  });
});
