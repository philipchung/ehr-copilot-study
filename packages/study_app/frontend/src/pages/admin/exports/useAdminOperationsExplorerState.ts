import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from "react";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";

import { queryKeys } from "../../../api/queryKeys";
import {
  type OperationsFeedItem,
  getRuntimeSettings,
  listOperationsFeed,
  queueOverdueScan,
  runExports,
  runPendingJobs,
  runPgDump,
  sendRaterStatusEmails,
  testRuntimePath,
} from "../../../api/admin";
import {
  formatActionErrorToast,
  useToast,
} from "../../../components/common/ToastProvider";
import { useHydratedFormState } from "../../../hooks/useHydratedFormState";
import { usePersistentLocalState } from "../../../hooks/usePersistentLocalState";
import { useUnsavedChangesGuard } from "../../../hooks/useUnsavedChangesGuard";
import { stableJsonEqual } from "../../../stableJson";
import { EXPORT_LEDGER_PAGE_SIZE } from "../adminPageHelpers";
import {
  type AdminOperationsSearch,
  sanitizeAdminOperationsSearch,
} from "../workspace";
import { type ActiveFilterEntry } from "./AppliedFiltersMenu";
import {
  humanizeOperationsJobTypeValue,
  humanizeOperationsStatusValue,
} from "./operationsDisplay";
import {
  type OperationsPathTarget,
  type OperationsSettingsDraft,
  type OperationsSettingsField,
  type OperationsSettingsFieldErrors,
  RuntimeSettingsConflictError,
  buildOperationsSettingsDraft,
  diffOperationsSettingsPatch,
  getOperationsSettingsFieldForTarget,
  persistRuntimeSettings,
  runtimeSettingsValidationIssues,
  writeLatestRuntimeSettingsQueryData,
} from "../runtimeSettingsHelpers";

const OPERATIONS_SETTINGS_AUTOSAVE_DELAY_MS = 800;
const IMMEDIATE_AUTOSAVE_FIELDS = new Set<keyof OperationsSettingsDraft>([
  "scheduler_enabled",
  "auto_overdue_scan_enabled",
  "auto_nightly_exports_enabled",
  "auto_pg_dump_enabled",
  "auto_rater_status_emails_enabled",
  "json_export_enabled",
  "jsonl_export_enabled",
  "csv_export_enabled",
  "parquet_export_enabled",
  "pg_dump_enabled",
]);

function normalizeRuntimeSettingsIssueMessage(message: string) {
  return message
    .replace(/^Input should be /, "Must be ")
    .replace(/^Value error, /, "")
    .replace(/^Field required$/, "Required.");
}

function isOperationsSettingsField(value: string | null): value is OperationsSettingsField {
  return (
    value === "overdue_scan_interval_minutes" ||
    value === "nightly_exports_time_local" ||
    value === "nightly_pg_dump_time_local" ||
    value === "primary_export_dir" ||
    value === "secondary_export_dir" ||
    value === "backup_dir" ||
    value === "secondary_backup_dir"
  );
}

const SETTINGS_INPUT_ARIA_LABELS: Partial<Record<OperationsSettingsField, string>> = {
  overdue_scan_interval_minutes: "Overdue scan cadence (minutes)",
  nightly_exports_time_local: "Nightly export time",
  nightly_pg_dump_time_local: "Nightly pg_dump time",
  primary_export_dir: "Primary export directory",
  secondary_export_dir: "Secondary export directory",
  backup_dir: "Backup directory",
  secondary_backup_dir: "Secondary backup directory",
};

function changedOperationsSettingsFields(
  previous: OperationsSettingsDraft,
  next: OperationsSettingsDraft,
) {
  return (Object.keys(next) as Array<keyof OperationsSettingsDraft>).filter(
    (field) => !stableJsonEqual(previous[field], next[field]),
  );
}

export function useAdminOperationsExplorerState(enabled: boolean) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const search = useSearch({ from: "/admin/exports" });
  const toast = useToast();
  const [persistedIsDrawerOpen, setPersistedIsDrawerOpen] = usePersistentLocalState(
    "study-app:drawer:operations",
    () => false,
  );
  const runtimeSettingsQuery = useQuery({
    queryKey: queryKeys.admin.runtimeSettings(),
    queryFn: getRuntimeSettings,
    enabled,
  });
  const feedQuery = useQuery({
    queryKey: queryKeys.operations.feed({
      job_type: search.job_type,
      page: search.page ?? 1,
      search: search.search,
      source: search.source,
      status: search.status,
    }),
    queryFn: () =>
      listOperationsFeed({
        job_type: search.job_type,
        page: search.page ?? 1,
        page_size: EXPORT_LEDGER_PAGE_SIZE,
        search: search.search,
        source: search.source,
        status: search.status,
      }),
    enabled,
    placeholderData: (previousData) => previousData,
  });
  const runtimeSettingsSource = runtimeSettingsQuery.data?.settings ?? null;
  const runtimeSettingsDraftSource = useMemo(
    () =>
      runtimeSettingsSource
        ? buildOperationsSettingsDraft(runtimeSettingsSource)
        : null,
    [runtimeSettingsSource],
  );
  const {
    value: settingsForm,
    setValue: setSettingsForm,
    replaceFromSource: replaceSettingsForm,
    isDirty: hasUnsavedSettingsChanges,
  } = useHydratedFormState<OperationsSettingsDraft>(
    runtimeSettingsDraftSource,
  );
  const [settingsBaselineUpdatedAt, setSettingsBaselineUpdatedAt] = useState<string | null>(
    runtimeSettingsSource?.updated_at ?? null,
  );
  const settingsFormRef = useRef<OperationsSettingsDraft | null>(settingsForm);
  const settingsBaselineRef = useRef<OperationsSettingsDraft | null>(runtimeSettingsDraftSource);
  const settingsBaselineUpdatedAtRef = useRef<string | null>(settingsBaselineUpdatedAt);
  const settingsRevisionRef = useRef(0);
  const activeSettingsSaveRef = useRef<Promise<boolean> | null>(null);
  const queuedSettingsSaveRef = useRef<"auto" | "manual" | null>(null);
  const settingsAutosaveTimeoutRef = useRef<number | null>(null);
  const [isSettingsSavePending, setIsSettingsSavePending] = useState(false);
  const [settingsSaveError, setSettingsSaveError] = useState<string | null>(null);
  const [serverSettingsFieldErrors, setServerSettingsFieldErrors] =
    useState<OperationsSettingsFieldErrors>({});
  const [serverSettingsValidationMessages, setServerSettingsValidationMessages] = useState<
    string[]
  >([]);
  const settingsSaveState = useMemo(
    () =>
      settingsForm
        ? diffOperationsSettingsPatch(runtimeSettingsDraftSource, settingsForm, {
            expectedUpdatedAt: settingsBaselineUpdatedAt,
          })
        : null,
    [runtimeSettingsDraftSource, settingsBaselineUpdatedAt, settingsForm],
  );
  const settingsFieldErrors = useMemo(
    () => ({
      ...serverSettingsFieldErrors,
      ...(settingsSaveState?.fieldErrors ?? {}),
    }),
    [serverSettingsFieldErrors, settingsSaveState],
  );
  const settingsValidationMessages = useMemo(() => {
    const messages = new Set<string>(serverSettingsValidationMessages);
    Object.values(settingsFieldErrors).forEach((message) => {
      if (message) {
        messages.add(message);
      }
    });
    return Array.from(messages);
  }, [serverSettingsFieldErrors, serverSettingsValidationMessages, settingsFieldErrors]);
  const hasInvalidSettingsDraft =
    hasUnsavedSettingsChanges && settingsValidationMessages.length > 0;
  const [pathTestResults, setPathTestResults] = useState<{
    primary: string | null;
    secondary: string | null;
    backup: string | null;
    secondaryBackup: string | null;
  }>({
    primary: null,
    secondary: null,
    backup: null,
    secondaryBackup: null,
  });
  const [isQueueOverdueScanPending, setIsQueueOverdueScanPending] = useState(false);
  const [isRunExportsPending, setIsRunExportsPending] = useState(false);
  const [isRunPendingJobsPending, setIsRunPendingJobsPending] = useState(false);
  const [isRunPgDumpPending, setIsRunPgDumpPending] = useState(false);
  const [isSendRaterStatusEmailsPending, setIsSendRaterStatusEmailsPending] = useState(false);
  const unsavedChangesGuard = useUnsavedChangesGuard({
    enabled,
    hasPendingSync: hasUnsavedSettingsChanges || isSettingsSavePending,
    hasConflict: false,
  });
  const [navigationResolutionMode, setNavigationResolutionMode] = useState<
    "idle" | "saving" | "prompt"
  >("idle");

  useEffect(() => {
    settingsFormRef.current = settingsForm;
  }, [settingsForm]);

  useEffect(() => {
    settingsBaselineRef.current = runtimeSettingsDraftSource;
  }, [runtimeSettingsDraftSource]);

  useEffect(() => {
    settingsBaselineUpdatedAtRef.current = settingsBaselineUpdatedAt;
  }, [settingsBaselineUpdatedAt]);

  useEffect(() => {
    if (!hasUnsavedSettingsChanges) {
      setSettingsBaselineUpdatedAt(runtimeSettingsSource?.updated_at ?? null);
    }
  }, [hasUnsavedSettingsChanges, runtimeSettingsSource?.updated_at]);

  const runQueuedSettingsSave = useCallback(function runQueuedSettingsSave():
    | Promise<boolean>
    | null {
    if (activeSettingsSaveRef.current) {
      return activeSettingsSaveRef.current;
    }
    if (!queuedSettingsSaveRef.current) {
      return null;
    }
    const queuedMode = queuedSettingsSaveRef.current;
    queuedSettingsSaveRef.current = null;
    const currentSettings = settingsFormRef.current;
    const currentBaseline = settingsBaselineRef.current;
    if (!currentSettings) {
      return null;
    }
    const currentSaveState = diffOperationsSettingsPatch(currentBaseline, currentSettings, {
      expectedUpdatedAt: settingsBaselineUpdatedAtRef.current,
    });
    if (!currentSaveState.payload) {
      if (
        queuedMode === "manual" &&
        hasUnsavedSettingsChanges &&
        Object.keys(currentSaveState.fieldErrors).length > 0
      ) {
        setSettingsSaveError("Resolve the highlighted settings errors before saving.");
      }
      return Promise.resolve(!hasUnsavedSettingsChanges);
    }

    const attemptedRevision = settingsRevisionRef.current;
    const attemptedSettings = currentSettings;
    const request = (async (): Promise<boolean> => {
      setIsSettingsSavePending(true);
      setSettingsSaveError(null);
      try {
        const response = await persistRuntimeSettings(queryClient, currentSaveState.payload!);
        const responseDraft = buildOperationsSettingsDraft(response.settings);
        const latestDraft = settingsFormRef.current;
        setServerSettingsFieldErrors({});
        setServerSettingsValidationMessages([]);
        if (
          latestDraft &&
          (settingsRevisionRef.current !== attemptedRevision ||
            !stableJsonEqual(latestDraft, attemptedSettings))
        ) {
          setSettingsBaselineUpdatedAt(response.settings.updated_at);
        } else {
          replaceSettingsForm(responseDraft);
          setSettingsBaselineUpdatedAt(response.settings.updated_at);
        }
        return true;
      } catch (error) {
        if (error instanceof RuntimeSettingsConflictError) {
          const latestDraft = settingsFormRef.current;
          const latestResponseDraft = buildOperationsSettingsDraft(error.latest.settings);
          writeLatestRuntimeSettingsQueryData(queryClient, error.latest);
          replaceSettingsForm(latestResponseDraft);
          setSettingsBaselineUpdatedAt(error.latest.settings.updated_at);
          if (latestDraft) {
            setSettingsForm(latestDraft);
          }
          setSettingsSaveError(
            "Runtime settings changed elsewhere. Review the latest values and retry.",
          );
          return false;
        }

        const issues = runtimeSettingsValidationIssues(error);
        const nextFieldErrors: OperationsSettingsFieldErrors = {};
        const nextMessages: string[] = [];
        for (const issue of issues) {
          const message = normalizeRuntimeSettingsIssueMessage(issue.message);
          if (isOperationsSettingsField(issue.field)) {
            nextFieldErrors[issue.field] = message;
            continue;
          }
          nextMessages.push(message);
        }
        setServerSettingsFieldErrors(nextFieldErrors);
        setServerSettingsValidationMessages(nextMessages);
        setSettingsSaveError(
          issues.length > 0
            ? nextMessages[0] ?? "Operations settings still need attention."
            : formatActionErrorToast(
                "save operations settings",
                error,
                "Failed to save operations settings.",
              ),
        );
        return false;
      } finally {
        setIsSettingsSavePending(false);
      }
    })();

    activeSettingsSaveRef.current = request.then(async (success) => {
      activeSettingsSaveRef.current = null;
      if (queuedSettingsSaveRef.current) {
        const nextSuccess = await runQueuedSettingsSave();
        return success && (nextSuccess ?? false);
      }
      return success;
    });
    return activeSettingsSaveRef.current;
  }, [hasUnsavedSettingsChanges, queryClient, replaceSettingsForm, toast]);

  const requestSettingsSave = useCallback(
    (mode: "auto" | "manual") => {
      queuedSettingsSaveRef.current =
        queuedSettingsSaveRef.current === "manual" || mode === "manual"
          ? "manual"
          : "auto";
      return runQueuedSettingsSave();
    },
    [runQueuedSettingsSave],
  );

  const scheduleSettingsAutosave = useCallback(
    (draft: OperationsSettingsDraft, mode: "immediate" | "debounced") => {
      if (settingsAutosaveTimeoutRef.current !== null) {
        window.clearTimeout(settingsAutosaveTimeoutRef.current);
        settingsAutosaveTimeoutRef.current = null;
      }
      const nextSaveState = diffOperationsSettingsPatch(
        settingsBaselineRef.current,
        draft,
        {
          expectedUpdatedAt: settingsBaselineUpdatedAtRef.current,
        },
      );
      if (!nextSaveState.payload) {
        return;
      }
      if (Object.keys(nextSaveState.fieldErrors).length > 0) {
        return;
      }
      if (mode === "immediate") {
        requestSettingsSave("auto");
        return;
      }
      settingsAutosaveTimeoutRef.current = window.setTimeout(() => {
        requestSettingsSave("auto");
      }, OPERATIONS_SETTINGS_AUTOSAVE_DELAY_MS);
    },
    [requestSettingsSave],
  );

  const updateSettingsForm = useCallback(
    (next: SetStateAction<OperationsSettingsDraft>) => {
      const current = settingsFormRef.current;
      if (!current) {
        return;
      }
      const resolved =
        typeof next === "function"
          ? (next as (current: OperationsSettingsDraft) => OperationsSettingsDraft)(current)
          : next;
      if (stableJsonEqual(current, resolved)) {
        return;
      }
      const changedFields = changedOperationsSettingsFields(current, resolved);
      settingsRevisionRef.current += 1;
      settingsFormRef.current = resolved;
      setServerSettingsFieldErrors({});
      setServerSettingsValidationMessages([]);
      setSettingsSaveError(null);
      setSettingsForm(resolved);
      scheduleSettingsAutosave(
        resolved,
        changedFields.length > 0 &&
          changedFields.every((field) => IMMEDIATE_AUTOSAVE_FIELDS.has(field))
          ? "immediate"
          : "debounced",
      );
    },
    [scheduleSettingsAutosave, setSettingsForm],
  );

  useEffect(() => {
    setPathTestResults({
      primary: null,
      secondary: null,
      backup: null,
      secondaryBackup: null,
    });
  }, [
    settingsForm?.primary_export_dir,
    settingsForm?.secondary_export_dir,
    settingsForm?.backup_dir,
    settingsForm?.secondary_backup_dir,
  ]);

  const feed =
    feedQuery.data ?? {
      items: [],
      total: 0,
      page: 1,
      page_size: EXPORT_LEDGER_PAGE_SIZE,
      filter_options: {
        job_types: [],
        statuses: [],
        sources: [],
      },
    };

  const navigateToOperations = useCallback((
    next:
      | AdminOperationsSearch
      | ((current: AdminOperationsSearch) => AdminOperationsSearch),
    replace = false,
  ) =>
    navigate({
      to: "/admin/exports",
      search: (current) =>
        sanitizeAdminOperationsSearch(
          typeof next === "function" ? next(sanitizeAdminOperationsSearch(current)) : next,
        ),
      replace,
    }),
  [navigate]);
  const isDrawerOpen = search.settings === "operations" || persistedIsDrawerOpen;
  const openDrawer = useCallback(() => {
    setPersistedIsDrawerOpen(true);
    if (search.settings !== "operations") {
      void navigateToOperations(
        (current) => ({
          ...current,
          settings: "operations",
        }),
        true,
      );
    }
  }, [navigateToOperations, search.settings, setPersistedIsDrawerOpen]);

  const closeDrawer = useCallback(() => {
    setPersistedIsDrawerOpen(false);
    if (search.settings) {
      void navigateToOperations(
        (current) => ({
          ...current,
          settings: undefined,
        }),
        true,
      );
    }
  }, [navigateToOperations, search.settings, setPersistedIsDrawerOpen]);

  const focusFirstInvalidSettingsField = useCallback(() => {
    const invalidField = (
      Object.keys(settingsFieldErrors) as OperationsSettingsField[]
    ).find((field) => Boolean(settingsFieldErrors[field]));
    if (!invalidField) {
      return;
    }
    const ariaLabel = SETTINGS_INPUT_ARIA_LABELS[invalidField];
    if (!ariaLabel) {
      return;
    }
    window.requestAnimationFrame(() => {
      const element = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(
        `[aria-label="${ariaLabel}"]`,
      );
      element?.focus();
    });
  }, [settingsFieldErrors]);

  const flushSettingsSave = useCallback(async () => {
    if (settingsAutosaveTimeoutRef.current !== null) {
      window.clearTimeout(settingsAutosaveTimeoutRef.current);
      settingsAutosaveTimeoutRef.current = null;
    }
    if (!hasUnsavedSettingsChanges) {
      return !hasInvalidSettingsDraft && !settingsSaveError;
    }
    const request = requestSettingsSave("manual");
    if (!request) {
      return !hasInvalidSettingsDraft;
    }
    const success = await request;
    return success;
  }, [
    hasInvalidSettingsDraft,
    hasUnsavedSettingsChanges,
    requestSettingsSave,
    settingsSaveError,
  ]);

  const requestCloseDrawer = useCallback(async () => {
    if (hasInvalidSettingsDraft) {
      setSettingsSaveError("Resolve the highlighted settings errors before closing the drawer.");
      focusFirstInvalidSettingsField();
      return false;
    }
    if (settingsSaveError) {
      return false;
    }
    const saved = await flushSettingsSave();
    if (!saved) {
      if (hasInvalidSettingsDraft) {
        focusFirstInvalidSettingsField();
      }
      return false;
    }
    closeDrawer();
    return true;
  }, [
    closeDrawer,
    flushSettingsSave,
    focusFirstInvalidSettingsField,
    hasInvalidSettingsDraft,
    settingsSaveError,
  ]);

  useEffect(() => {
    if (!unsavedChangesGuard.isBlocked) {
      setNavigationResolutionMode("idle");
      return;
    }
    if (hasInvalidSettingsDraft || settingsSaveError) {
      setNavigationResolutionMode("prompt");
      openDrawer();
      if (hasInvalidSettingsDraft) {
        focusFirstInvalidSettingsField();
      }
      return;
    }
    if (navigationResolutionMode === "saving") {
      return;
    }
    setNavigationResolutionMode("saving");
    void (async () => {
      const saved = await flushSettingsSave();
      if (saved) {
        unsavedChangesGuard.proceed?.();
        return;
      }
      setNavigationResolutionMode("prompt");
      openDrawer();
      focusFirstInvalidSettingsField();
    })();
  }, [
    flushSettingsSave,
    focusFirstInvalidSettingsField,
    hasInvalidSettingsDraft,
    navigationResolutionMode,
    openDrawer,
    settingsSaveError,
    unsavedChangesGuard.isBlocked,
    unsavedChangesGuard.proceed,
  ]);

  const setIsDrawerOpen: Dispatch<SetStateAction<boolean>> = (next) => {
    const nextValue = typeof next === "function" ? next(isDrawerOpen) : next;
    if (nextValue) {
      openDrawer();
      return;
    }
    void requestCloseDrawer();
  };

  const applyFilter = (next: Partial<AdminOperationsSearch>) =>
    void navigateToOperations(
      (current) => ({
        ...current,
        ...next,
        page: 1,
      }),
      true,
    );

  const clearAllFilters = () =>
    void navigateToOperations(
      (current) => ({
        ...current,
        job_type: undefined,
        status: undefined,
        source: undefined,
        search: undefined,
        page: 1,
      }),
      true,
    );

  const selectedRow =
    feed.items.find((item) => item.id === search.focus_row || item.row_key === search.focus_row) ??
    null;

  useEffect(() => {
    if (!search.focus_row || feedQuery.isLoading) {
      return;
    }
    if (selectedRow) {
      return;
    }
    void navigateToOperations(
      (current) => ({
        ...current,
        focus_row: undefined,
      }),
      true,
    );
  }, [
    feedQuery.isLoading,
    navigateToOperations,
    search.focus_row,
    selectedRow,
  ]);

  const activeFilterEntries = useMemo(() => {
    const entries: ActiveFilterEntry[] = [];
    if (search.search) {
      entries.push({
        key: "search",
        display: `Search: ${search.search}`,
        clear: { search: undefined },
      });
    }
    if (search.job_type) {
      entries.push({
        key: "job_type",
        display: `Job: ${humanizeOperationsJobTypeValue(search.job_type)}`,
        clear: { job_type: undefined },
      });
    }
    if (search.status) {
      entries.push({
        key: "status",
        display: `Status: ${humanizeOperationsStatusValue(search.status)}`,
        clear: { status: undefined },
      });
    }
    if (search.source) {
      entries.push({
        key: "source",
        display: `Source: ${search.source}`,
        clear: { source: undefined },
      });
    }
    return entries;
  }, [search.job_type, search.search, search.source, search.status]);

  useEffect(
    () => () => {
      if (settingsAutosaveTimeoutRef.current !== null) {
        window.clearTimeout(settingsAutosaveTimeoutRef.current);
        settingsAutosaveTimeoutRef.current = null;
      }
    },
    [],
  );

  return {
    activeFilterEntries,
    applyFilter,
    clearAllFilters,
    feed,
    feedQuery,
    hasActiveFilters: activeFilterEntries.length > 0,
    isDrawerOpen,
    isQueueOverdueScanPending,
    isRunExportsPending,
    isRunPendingJobsPending,
    isRunPgDumpPending,
    isSendRaterStatusEmailsPending,
    navigatePage: (direction: "next" | "previous") =>
      void navigateToOperations((current) => ({
        ...current,
        page:
          direction === "previous"
            ? Math.max(1, (current.page ?? 1) - 1)
            : Math.min(
                Math.max(1, Math.ceil(feed.total / feed.page_size)),
                (current.page ?? 1) + 1,
              ),
      })),
    onQueueOverdueScan: async () => {
      if (isQueueOverdueScanPending) {
        return;
      }
      setIsQueueOverdueScanPending(true);
      try {
        await queueOverdueScan();
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.operations.feedRoot() }),
          queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
        ]);
        toast.success("Overdue scan queued.");
      } catch (error) {
        toast.error(
          formatActionErrorToast("queue an overdue scan", error, "Failed to queue an overdue scan."),
        );
      } finally {
        setIsQueueOverdueScanPending(false);
      }
    },
    onRunExports: async () => {
      if (isRunExportsPending) {
        return;
      }
      setIsRunExportsPending(true);
      try {
        await runExports();
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.operations.feedRoot() }),
          queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
        ]);
        toast.success("Export run queued.");
      } catch (error) {
        toast.error(
          formatActionErrorToast("queue an export run", error, "Failed to queue an export run."),
        );
      } finally {
        setIsRunExportsPending(false);
      }
    },
    onRunPendingJobs: async () => {
      if (isRunPendingJobsPending) {
        return;
      }
      setIsRunPendingJobsPending(true);
      try {
        await runPendingJobs();
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.operations.feedRoot() }),
          queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
        ]);
        toast.success("Pending jobs dispatched.");
      } catch (error) {
        toast.error(
          formatActionErrorToast("run pending jobs", error, "Failed to run pending jobs."),
        );
      } finally {
        setIsRunPendingJobsPending(false);
      }
    },
    onRunPgDump: async () => {
      if (isRunPgDumpPending) {
        return;
      }
      setIsRunPgDumpPending(true);
      try {
        await runPgDump();
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.operations.feedRoot() }),
          queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
        ]);
        toast.success("pg_dump backup queued.");
      } catch (error) {
        toast.error(
          formatActionErrorToast(
            "queue a pg_dump backup",
            error,
            "Failed to queue a pg_dump backup.",
          ),
        );
      } finally {
        setIsRunPgDumpPending(false);
      }
    },
    onSendRaterStatusEmails: async () => {
      if (isSendRaterStatusEmailsPending) {
        return;
      }
      setIsSendRaterStatusEmailsPending(true);
      try {
        const result = await sendRaterStatusEmails();
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.operations.feedRoot() }),
          queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
        ]);
        toast.success(
          result.delivery_count > 0
            ? "Rater status emails queued."
            : "No rater status emails were queued.",
        );
      } catch (error) {
        toast.error(
          formatActionErrorToast(
            "send rater status emails",
            error,
            "Failed to send rater status emails.",
          ),
        );
      } finally {
        setIsSendRaterStatusEmailsPending(false);
      }
    },
    onSaveSettings: async () => {
      await flushSettingsSave();
    },
    onTestWriteAccess: async (
      target: OperationsPathTarget,
    ) => {
      if (!settingsForm || !runtimeSettingsSource) {
        return;
      }
      const field = getOperationsSettingsFieldForTarget(target);
      if (settingsFieldErrors[field]) {
        setSettingsSaveError("Resolve the highlighted settings errors before continuing.");
        return;
      }
      if (hasUnsavedSettingsChanges) {
        const saved = await flushSettingsSave();
        if (!saved) {
          return;
        }
      }
      const pathByTarget = {
        primary: settingsForm.primary_export_dir || runtimeSettingsSource.effective_primary_export_dir,
        secondary:
          settingsForm.secondary_export_dir || runtimeSettingsSource.effective_secondary_export_dir || "",
        backup: settingsForm.backup_dir || runtimeSettingsSource.effective_backup_dir,
        secondaryBackup:
          settingsForm.secondary_backup_dir || runtimeSettingsSource.effective_secondary_backup_dir || "",
      } as const;
      const path = pathByTarget[target];
      if (!path) {
        const detail =
          target === "secondary"
            ? "No secondary export directory is configured."
            : target === "secondaryBackup"
              ? "No secondary backup directory is configured."
              : "No path is configured.";
        setPathTestResults((current) => ({ ...current, [target]: detail }));
        toast.error(detail);
        return;
      }
      try {
        const result = await testRuntimePath(path);
        const detail = `${path} -> ${result.detail}`;
        setPathTestResults((current) => ({ ...current, [target]: detail }));
        if (result.ok) {
          toast.success(`Write access confirmed for the ${target} path.`);
          return;
        }
        toast.error(detail);
      } catch (error) {
        toast.error(
          formatActionErrorToast(
            `test write access for the ${target} path`,
            error,
            `Failed to test write access for the ${target} path.`,
          ),
        );
      }
    },
    pathTestResults,
    runtimeSettingsQuery,
    search,
    selectedRow,
    settingsSource: runtimeSettingsSource,
    settingsFieldErrors,
    settingsSaveError,
    settingsValidationMessages,
    hasInvalidSettingsDraft,
    hasUnsavedSettingsChanges,
    isSettingsSavePending,
    isNavigatingAfterSave: unsavedChangesGuard.isBlocked && navigationResolutionMode === "saving",
    onLeavePageWithoutSaving: () => {
      setNavigationResolutionMode("idle");
      unsavedChangesGuard.proceed?.();
    },
    onStayOnPage: () => {
      setNavigationResolutionMode("idle");
      unsavedChangesGuard.reset?.();
    },
    shouldShowNavigationWarning:
      unsavedChangesGuard.isBlocked && navigationResolutionMode === "prompt",
    setIsDrawerOpen,
    setSettingsForm: updateSettingsForm,
    settingsForm,
    toggleFocusedRow: (row: OperationsFeedItem) =>
      void navigateToOperations((current) => ({
        ...current,
        focus_row:
          current.focus_row === row.id || current.focus_row === row.row_key
            ? undefined
            : row.id,
      })),
  };
}

export type AdminOperationsExplorerState = ReturnType<typeof useAdminOperationsExplorerState>;
