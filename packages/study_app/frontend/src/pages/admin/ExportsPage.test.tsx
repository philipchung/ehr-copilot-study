import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../../test/queryClient";
import { ExportsPage } from "./ExportsPage";

const getRuntimeSettingsMock = vi.fn();
const listOperationsFeedMock = vi.fn();
const useProtectedPageMock = vi.fn();
const navigateMock = vi.fn();
let currentSearch: Record<string, unknown> = {};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useSearch: () => currentSearch,
}));

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    getRuntimeSettings: (...args: unknown[]) => getRuntimeSettingsMock(...args),
    listOperationsFeed: (...args: unknown[]) => listOperationsFeedMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../hooks/usePersistentLocalState", () => ({
  usePersistentLocalState: <TValue,>(_storageKey: string, initializer: () => TValue) => [
    initializer(),
    vi.fn(),
  ],
}));

vi.mock("../../hooks/useElementHeight", () => ({
  useElementHeight: () => ({ height: 0, ref: vi.fn() }),
}));

vi.mock("../../components/common/PageScaffold", () => ({
  ActionButton: (props: {
    label: string;
    onClick?: () => void;
    ariaLabel?: string;
    disabled?: boolean;
  }) => (
    <button
      type="button"
      aria-label={props.ariaLabel}
      disabled={props.disabled}
      onClick={() => props.onClick?.()}
    >
      {props.label}
    </button>
  ),
  ErrorState: (props: { message: string; onRetry?: () => unknown; retryLabel?: string }) => (
    <div>
      <div>{props.message}</div>
      {props.onRetry ? (
        <button type="button" onClick={() => void props.onRetry?.()}>
          {props.retryLabel ?? "Retry"}
        </button>
      ) : null}
    </div>
  ),
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
  PageLayout: (props: { children?: ReactNode; title: string }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

vi.mock("../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode; title: string }) => (
    <div>
      <div>{props.title}</div>
      {props.children}
    </div>
  ),
}));

vi.mock("../../hooks/useUnsavedChangesGuard", () => ({
  useUnsavedChangesGuard: () => ({
    shouldWarn: false,
    isBlocked: false,
    proceed: undefined,
    reset: undefined,
  }),
}));

vi.mock("./exports/OperationsSettingsDrawer", () => ({
  OperationsSettingsDrawer: (props: { isDrawerOpen: boolean }) =>
    props.isDrawerOpen ? <div>Operations Settings</div> : null,
}));

vi.mock("../../components/common/ToastProvider", () => ({
  formatActionErrorToast: (_action: string, error: unknown, fallbackMessage: string) =>
    error instanceof Error && error.message.trim() ? error.message : fallbackMessage,
  useToast: () => ({
    error: vi.fn(),
    success: vi.fn(),
  }),
}));

vi.mock("../../components/PageNavBar", () => ({
  PageNavBar: () => null,
}));

function createQueryClient() {
  return createTestQueryClient();
}

function buildSettings() {
  return {
    operations: [
      {
        enabled: true,
        job_type: "nightly_exports",
        label: "Nightly Export Job",
        last_status: "succeeded",
        next_run_at: "2030-05-02T03:00:00Z",
      },
    ],
    settings: {
      auto_nightly_exports_enabled: true,
      auto_overdue_scan_enabled: true,
      auto_pg_dump_enabled: true,
      auto_rater_status_emails_enabled: false,
      backup_dir: null,
      component_1_goal_cases: 250,
      component_2_goal_cases: 250,
      component_3_goal_cases: 250,
      component_4_goal_cases: 250,
      csv_export_enabled: true,
      effective_backup_dir: "/tmp/backups",
      effective_primary_export_dir: "/tmp/exports",
      effective_secondary_backup_dir: null,
      effective_secondary_export_dir: null,
      future_auto_created_blocks_intake_enabled: false,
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

function buildJobRow(overrides: Record<string, unknown> = {}) {
  return {
    error_text: null,
    finished_at: null,
    id: "job-1",
    is_legacy: false,
    job_type: "manual_exports",
    occurred_at: "2030-05-01T12:00:00Z",
    output_count: 0,
    output_summary: null,
    outputs: [],
    payload_json: { source: "manual" },
    row_key: "job:job-1",
    scheduled_at: "2030-05-01T12:00:00Z",
    source: "manual",
    started_at: null,
    status: "pending",
    ...overrides,
  };
}

function buildLegacyExportRow(overrides: Record<string, unknown> = {}) {
  return {
    error_text: null,
    finished_at: "2030-05-01T12:00:00Z",
    id: "export-1",
    is_legacy: true,
    job_type: "exports",
    occurred_at: "2030-05-01T12:00:00Z",
    output_count: 1,
    output_summary: "rater-role-case-counts-cumulative.csv",
    outputs: [
      {
        artifact_path: "/tmp/exports/rater-role-case-counts-cumulative.csv",
        content_hash: "hash-1",
        id: "export-1",
        output_type: "rater_role_case_counts_cumulative_csv",
        previous_output_id: null,
        size_bytes: 2048,
        status: "succeeded",
      },
    ],
    payload_json: null,
    row_key: "export_run:export-1",
    scheduled_at: "2030-05-01T12:00:00Z",
    source: "legacy",
    started_at: "2030-05-01T12:00:00Z",
    status: "succeeded",
    ...overrides,
  };
}

function buildFeed(items: Array<Record<string, unknown>>) {
  return {
    filter_options: {
      job_types: ["manual_exports", "exports"],
      sources: ["legacy", "manual"],
      statuses: ["pending", "succeeded"],
    },
    items,
    page: 1,
    page_size: 50,
    total: items.length,
  };
}

describe("ExportsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    currentSearch = {};
    useProtectedPageMock.mockReturnValue({
      data: {
        display_timezone: "America/Los_Angeles",
        id: "admin-1",
        roles: ["admin"],
        study_timezone: "America/Los_Angeles",
      },
      hasRequiredRole: true,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      isLoading: false,
      refetch: vi.fn(),
    });
  });

  it("retries all operations queries from the full-screen error state", async () => {
    getRuntimeSettingsMock.mockRejectedValue(new Error("Settings unavailable"));
    listOperationsFeedMock.mockRejectedValue(new Error("Feed unavailable"));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Unable to load operations data.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(getRuntimeSettingsMock).toHaveBeenCalledTimes(2);
      expect(listOperationsFeedMock).toHaveBeenCalledTimes(2);
    });
  });

  it("renders the unified operations feed and selected inspector row", async () => {
    currentSearch = { focus_row: "job-1" };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("button", { name: /Search/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open operations settings" })).not.toBeInTheDocument();
    expect(screen.getByText("Run exports now")).toBeInTheDocument();
    expect(screen.getByText("Run pending jobs")).toBeInTheDocument();
    expect(screen.getByText("Run pg_dump now")).toBeInTheDocument();
    expect(screen.getByText("Send rater emails now")).toBeInTheDocument();
    expect(screen.getByText("Queue overdue scan")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Operations feed" })).not.toBeInTheDocument();
    expect(screen.queryByText("Kind")).not.toBeInTheDocument();
    expect(screen.getAllByText("Manual Export Job").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Job: Manual Export Job")).toBeInTheDocument();
  });

  it("shows operation status details in the compact rail popover", async () => {
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByLabelText("Nightly Export Job operation status"));

    const popover = await screen.findByTestId("table-filter-popover");
    expect(within(popover).getByText("Nightly Export Job")).toBeInTheDocument();
    expect(within(popover).getByText("Last status")).toBeInTheDocument();
    expect(within(popover).getByText("Succeeded")).toBeInTheDocument();
    expect(within(popover).getByText("Enabled")).toBeInTheDocument();
    expect(within(popover).getByText("Yes")).toBeInTheDocument();
  });

  it("opens the operations settings drawer from the operations deep link", async () => {
    currentSearch = { settings: "operations" };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Operations Settings")).toBeInTheDocument();
  });

  it("toggles focused rows through URL-backed search state", async () => {
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    fireEvent.click((await screen.findAllByTestId("operations-row-job-job-1"))[0]!);

    expect(navigateMock).toHaveBeenCalledTimes(1);
    const navigateCall = navigateMock.mock.calls[0]?.[0];
    expect(navigateCall.to).toBe("/admin/exports");
    expect(Boolean(navigateCall.replace)).toBe(false);
    expect(navigateCall.search({})).toEqual({
      focus_row: "job-1",
    });
  });

  it("renders output details for a focused legacy export row", async () => {
    currentSearch = { focus_row: "export-1" };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(
      buildFeed([
        buildLegacyExportRow({
          outputs: [
            {
              artifact_path: "/tmp/exports/20300501T120000Z/archive.json",
              content_hash: "hash-1",
              id: "export-1",
              output_type: "rater_role_case_counts_cumulative_csv",
              previous_output_id: null,
              size_bytes: 2048,
              status: "succeeded",
            },
          ],
        }),
      ]),
    );

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: "Job: Export Job" })).toBeInTheDocument();
    expect(screen.getAllByText("Legacy record").length).toBeGreaterThan(0);
    expect(
      screen.getAllByText("/tmp/exports/20300501T120000Z/archive.json").length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/Artifact time \(America\/Los_Angeles\):/).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText("hash-1").length).toBeGreaterThan(0);
  });

  it("clears focus when closing the inspector", async () => {
    currentSearch = { focus_row: "job-1" };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    fireEvent.click(
      await screen.findByRole("button", { name: /Close details for Manual Export Job/i }),
    );

    expect(navigateMock.mock.calls.length).toBeGreaterThanOrEqual(1);
    const navigateCall = navigateMock.mock.calls.at(-1)?.[0];
    expect(navigateCall.search(currentSearch)).toEqual({});
  });

  it("clears focus when the selected row disappears from the current feed", async () => {
    currentSearch = { focus_row: "job-1" };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledTimes(1);
    });

    const navigateCall = navigateMock.mock.calls[0]?.[0];
    expect(navigateCall.search(currentSearch)).toEqual({});
  });

  it("resets pagination when applying a search filter", async () => {
    currentSearch = { page: 3 };
    getRuntimeSettingsMock.mockResolvedValue(buildSettings());
    listOperationsFeedMock.mockResolvedValue(buildFeed([buildJobRow()]));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <ExportsPage />
      </QueryClientProvider>,
    );

    fireEvent.click((await screen.findAllByRole("button", { name: /Search/i }))[0]!);
    fireEvent.change(await screen.findByLabelText("Search operations feed"), {
      target: { value: "manual" },
    });

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledTimes(1);
    });

    const navigateCall = navigateMock.mock.calls[0]?.[0];
    expect(navigateCall.search(currentSearch)).toEqual({
      search: "manual",
      page: 1,
    });
  });
});
