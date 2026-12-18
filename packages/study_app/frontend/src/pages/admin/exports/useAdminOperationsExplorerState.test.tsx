import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { queryKeys } from "../../../api/queryKeys";
import { createTestQueryClient } from "../../../test/queryClient";
import { useAdminOperationsExplorerState } from "./useAdminOperationsExplorerState";

const getRuntimeSettingsMock = vi.fn();
const listOperationsFeedMock = vi.fn();
const sendRaterStatusEmailsMock = vi.fn();
const updateRuntimeSettingsMock = vi.fn();
const navigateMock = vi.fn();
const toastErrorMock = vi.fn();
const toastSuccessMock = vi.fn();
let currentSearch: Record<string, unknown> = {};
let runtimeSettingsResponse = buildRuntimeSettingsResponse();
let unsavedChangesGuardState: {
  shouldWarn: boolean;
  isBlocked: boolean;
  proceed?: () => void;
  reset?: () => void;
} = {
  shouldWarn: false,
  isBlocked: false,
};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useSearch: () => currentSearch,
}));

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>(
    "../../../api/admin",
  );
  return {
    ...actual,
    getRuntimeSettings: (...args: unknown[]) => getRuntimeSettingsMock(...args),
    listOperationsFeed: (...args: unknown[]) => listOperationsFeedMock(...args),
    sendRaterStatusEmails: (...args: unknown[]) => sendRaterStatusEmailsMock(...args),
    updateRuntimeSettings: (...args: unknown[]) => updateRuntimeSettingsMock(...args),
  };
});

vi.mock("../../../hooks/usePersistentLocalState", async () => {
  const React = await vi.importActual<typeof import("react")>("react");
  return {
    usePersistentLocalState: <TValue,>(_storageKey: string, initializer: () => TValue) =>
      React.useState(initializer()),
  };
});

vi.mock("../../../hooks/useUnsavedChangesGuard", () => ({
  useUnsavedChangesGuard: () => unsavedChangesGuardState,
}));

vi.mock("../../../components/common/ToastProvider", () => ({
  formatActionErrorToast: (_action: string, error: unknown, fallbackMessage: string) =>
    error instanceof Error && error.message.trim() ? error.message : fallbackMessage,
  useToast: () => ({
    error: toastErrorMock,
    success: toastSuccessMock,
  }),
}));

function createQueryClient() {
  return createTestQueryClient();
}

function createWrapper() {
  const queryClient = createQueryClient();
  return {
    queryClient,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  };
}

function buildRuntimeSettingsResponse(
  overrides: Record<string, unknown> = {},
) {
  return {
    operations: [],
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
      ...overrides,
    },
  };
}

function buildOperationsFeed() {
  return {
    filter_options: {
      job_types: [],
      sources: [],
      statuses: [],
    },
    items: [],
    page: 1,
    page_size: 50,
    total: 0,
  };
}

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

describe("useAdminOperationsExplorerState", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    currentSearch = {};
    runtimeSettingsResponse = buildRuntimeSettingsResponse();
    unsavedChangesGuardState = {
      shouldWarn: false,
      isBlocked: false,
    };
    getRuntimeSettingsMock.mockImplementation(async () => runtimeSettingsResponse);
    listOperationsFeedMock.mockResolvedValue(buildOperationsFeed());
    sendRaterStatusEmailsMock.mockResolvedValue({
      created_count: 2,
      delivery_count: 2,
      existing_count: 0,
      job: null,
      reactivated_count: 0,
    });
  });

  it("autosaves boolean toggles immediately", async () => {
    updateRuntimeSettingsMock.mockImplementation(async () => {
      runtimeSettingsResponse = buildRuntimeSettingsResponse({
        auto_rater_status_emails_enabled: true,
        updated_at: "2030-05-01T12:01:00Z",
      });
      return runtimeSettingsResponse;
    });
    const { wrapper } = createWrapper();
    const { result } = renderHook(() => useAdminOperationsExplorerState(true), {
      wrapper,
    });

    await waitFor(() => expect(result.current.settingsForm).not.toBeNull());

    act(() => {
      result.current.setSettingsForm({
        ...result.current.settingsForm!,
        auto_rater_status_emails_enabled: true,
      });
    });

    await waitFor(() =>
      expect(updateRuntimeSettingsMock).toHaveBeenCalledWith({
        expected_updated_at: "2030-05-01T12:00:00Z",
        auto_rater_status_emails_enabled: true,
        reason: "admin_settings_update",
      }),
    );
  });

  it("autosaves valid operations settings edits", async () => {
    updateRuntimeSettingsMock.mockImplementation(async () => {
      runtimeSettingsResponse = buildRuntimeSettingsResponse({
        nightly_exports_time_local: "03:30",
        updated_at: "2030-05-01T12:05:00Z",
      });
      return runtimeSettingsResponse;
    });
    const { wrapper, queryClient } = createWrapper();
    const { result } = renderHook(() => useAdminOperationsExplorerState(true), {
      wrapper,
    });

    await waitFor(() => expect(result.current.settingsForm).not.toBeNull());

    act(() => {
      result.current.setSettingsForm({
        ...result.current.settingsForm!,
        nightly_exports_time_local: "03:30",
      });
    });

    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 900));
    });

    await waitFor(() =>
      expect(updateRuntimeSettingsMock).toHaveBeenCalledWith({
        expected_updated_at: "2030-05-01T12:00:00Z",
        nightly_exports_time_local: "03:30",
        reason: "admin_settings_update",
      }),
    );
    await waitFor(() =>
      expect(
        queryClient.getQueryData(queryKeys.admin.runtimeSettings()),
      ).toMatchObject({
        settings: {
          nightly_exports_time_local: "03:30",
          updated_at: "2030-05-01T12:05:00Z",
        },
      }),
    );
  });

  it("queues manual rater status emails", async () => {
    const { wrapper } = createWrapper();
    const { result } = renderHook(() => useAdminOperationsExplorerState(true), {
      wrapper,
    });

    await waitFor(() => expect(result.current.settingsForm).not.toBeNull());

    await act(async () => {
      await result.current.onSendRaterStatusEmails();
    });

    expect(sendRaterStatusEmailsMock).toHaveBeenCalledTimes(1);
    expect(toastSuccessMock).toHaveBeenCalledWith("Rater status emails queued.");
  });

  it("does not autosave invalid drafts and keeps the drawer open when close is requested", async () => {
    currentSearch = { settings: "operations" };
    const { wrapper } = createWrapper();
    const { result } = renderHook(() => useAdminOperationsExplorerState(true), {
      wrapper,
    });

    await waitFor(() => expect(result.current.settingsForm).not.toBeNull());

    act(() => {
      result.current.setSettingsForm({
        ...result.current.settingsForm!,
        nightly_exports_time_local: "25:00",
      });
    });

    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 900));
    });

    expect(updateRuntimeSettingsMock).not.toHaveBeenCalled();
    expect(result.current.hasInvalidSettingsDraft).toBe(true);

    act(() => {
      result.current.setIsDrawerOpen(false);
    });

    expect(result.current.isDrawerOpen).toBe(true);
    expect(result.current.settingsFieldErrors.nightly_exports_time_local).toBe(
      "Nightly export time must use HH:MM (24-hour) format.",
    );
    expect(result.current.settingsSaveError).toBe(
      "Resolve the highlighted settings errors before closing the drawer.",
    );
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("preserves newer local edits when an older save finishes first and queues a follow-up save", async () => {
    const firstSave = createDeferred<ReturnType<typeof buildRuntimeSettingsResponse>>();
    const secondSave = createDeferred<ReturnType<typeof buildRuntimeSettingsResponse>>();
    updateRuntimeSettingsMock
      .mockImplementationOnce(() => firstSave.promise)
      .mockImplementationOnce(() => secondSave.promise);
    const { wrapper, queryClient } = createWrapper();
    const { result } = renderHook(() => useAdminOperationsExplorerState(true), {
      wrapper,
    });

    await waitFor(() => expect(result.current.settingsForm).not.toBeNull());

    act(() => {
      result.current.setSettingsForm({
        ...result.current.settingsForm!,
        nightly_exports_time_local: "03:00",
      });
    });

    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 900));
    });
    await waitFor(() => expect(updateRuntimeSettingsMock).toHaveBeenCalledTimes(1));

    act(() => {
      result.current.setSettingsForm({
        ...result.current.settingsForm!,
        nightly_exports_time_local: "04:00",
      });
    });

    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 900));
    });

    await act(async () => {
      runtimeSettingsResponse = buildRuntimeSettingsResponse({
        nightly_exports_time_local: "03:00",
        updated_at: "2030-05-01T12:05:00Z",
      });
      firstSave.resolve(
        runtimeSettingsResponse,
      );
      await Promise.resolve();
    });

    expect(result.current.settingsForm?.nightly_exports_time_local).toBe("04:00");
    await waitFor(() => expect(updateRuntimeSettingsMock).toHaveBeenCalledTimes(2));

    await act(async () => {
      runtimeSettingsResponse = buildRuntimeSettingsResponse({
        nightly_exports_time_local: "04:00",
        updated_at: "2030-05-01T12:06:00Z",
      });
      secondSave.resolve(
        runtimeSettingsResponse,
      );
      await Promise.resolve();
    });

    await waitFor(() =>
      expect(result.current.settingsForm?.nightly_exports_time_local).toBe("04:00"),
    );
    expect(
      queryClient.getQueryData(queryKeys.admin.runtimeSettings()),
    ).toMatchObject({
      settings: {
        nightly_exports_time_local: "04:00",
        updated_at: "2030-05-01T12:06:00Z",
      },
    });
  });
});
