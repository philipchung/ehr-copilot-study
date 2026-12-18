import { asPage, asString } from "./shared";

export type AdminOperationsSearch = {
  job_type?: string;
  status?: string;
  source?: string;
  search?: string;
  page?: number;
  focus_row?: string;
  settings?: "operations";
};

export function sanitizeAdminOperationsSearch(
  search: Record<string, unknown>,
): AdminOperationsSearch {
  const settingsValue = asString(search.settings);
  const normalized: AdminOperationsSearch = {
    job_type: asString(search.job_type),
    status: asString(search.status),
    source: asString(search.source),
    search: asString(search.search),
    page: asPage(search.page),
    focus_row: asString(search.focus_row),
    settings:
      settingsValue === "operations" || settingsValue === "intake-defaults"
        ? "operations"
        : undefined,
  };

  const hasCanonicalKeys = [
    search.job_type,
    search.status,
    search.source,
    search.search,
    search.focus_row,
    search.settings,
  ].some((value) => value !== undefined);
  const hasExplicitLegacyKeys = [
    search.kind,
    search.operation_type,
    search.export_type,
    search.job_status,
    search.focus_kind,
    search.focus_id,
  ].some((value) => value !== undefined);
  if (hasCanonicalKeys && !hasExplicitLegacyKeys) {
    return normalized;
  }

  const legacyKind = asString(search.kind);
  const legacyOperationType = asString(search.operation_type);
  const legacyExportType = asString(search.export_type);
  const legacyExportStatus = asString(search.status);
  const legacyJobType = asString(search.job_type);
  const legacyJobStatus = asString(search.job_status);
  const legacyFocusId = asString(search.focus_id);

  const mappedLegacyJobType =
    legacyJobType ??
    (legacyKind === "job" && legacyOperationType ? legacyOperationType : undefined);
  const mappedLegacyExportType =
    legacyExportType ??
    (legacyKind === "export_run" && legacyOperationType ? legacyOperationType : undefined);

  const hasLegacyExportFilters = Boolean(mappedLegacyExportType);
  const hasLegacyJobFilters = Boolean(mappedLegacyJobType || legacyJobStatus);
  const hasUnambiguousCanonicalKeys = [
    search.source,
    search.search,
    search.focus_row,
    search.settings,
  ].some((value) => value !== undefined);

  if (hasCanonicalKeys && hasUnambiguousCanonicalKeys) {
    const next: AdminOperationsSearch = {
      ...normalized,
      focus_row: normalized.focus_row ?? legacyFocusId,
    };

    if (!next.job_type) {
      if (hasLegacyExportFilters && !hasLegacyJobFilters) {
        next.job_type =
          mappedLegacyExportType === "pg_dump_backup" ? "pg_dump_backup" : "exports";
      } else if (hasLegacyJobFilters && !hasLegacyExportFilters) {
        next.job_type = mappedLegacyJobType;
      }
    }

    if (!next.status && hasLegacyJobFilters && !hasLegacyExportFilters) {
      next.status = legacyJobStatus;
    }

    return next;
  }

  const next: AdminOperationsSearch = {
    ...normalized,
    focus_row: legacyFocusId ? legacyFocusId : normalized.focus_row,
  };

  if (hasLegacyExportFilters && hasLegacyJobFilters) {
    const conflicted: AdminOperationsSearch = {};
    if (next.focus_row) {
      conflicted.focus_row = next.focus_row;
    }
    if (next.settings) {
      conflicted.settings = next.settings;
    }
    return conflicted;
  }
  if (hasLegacyExportFilters) {
    const exportJobType =
      mappedLegacyExportType === "pg_dump_backup" ? "pg_dump_backup" : "exports";
    return {
      ...next,
      job_type: exportJobType,
      status: legacyExportStatus,
    };
  }
  if (hasLegacyJobFilters) {
    return {
      ...next,
      job_type: mappedLegacyJobType,
      status: legacyJobStatus,
    };
  }
  return next;
}
