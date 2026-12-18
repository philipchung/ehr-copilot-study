import type { OperationsFeedItem, OperationsFeedOutput } from "../../../api/admin";
import {
  formatDateTimeLabelWithOptions,
  humanizeCaseStatus,
  humanizeExportType,
  humanizeJobType,
} from "../../../pageUtils";

function outputLabel(output: OperationsFeedOutput) {
  return output.artifact_path ?? humanizeExportType(output.output_type);
}

function parseUtcStamp(stamp: string) {
  const match = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/.exec(stamp);
  if (!match) {
    return null;
  }
  const [, year, month, day, hour, minute, second] = match;
  const yearValue = Number(year);
  const monthValue = Number(month);
  const dayValue = Number(day);
  const hourValue = Number(hour);
  const minuteValue = Number(minute);
  const secondValue = Number(second);
  const date = new Date(
    Date.UTC(0, monthValue - 1, dayValue, hourValue, minuteValue, secondValue),
  );
  date.setUTCFullYear(yearValue);
  if (
    date.getUTCFullYear() !== yearValue ||
    date.getUTCMonth() !== monthValue - 1 ||
    date.getUTCDate() !== dayValue ||
    date.getUTCHours() !== hourValue ||
    date.getUTCMinutes() !== minuteValue ||
    date.getUTCSeconds() !== secondValue
  ) {
    return null;
  }
  return `${year}-${month}-${day}T${hour}:${minute}:${second}Z`;
}

export function artifactTimestampFromPath(path: string | null | undefined) {
  if (!path) {
    return null;
  }
  const segments = path.split("/").filter(Boolean);
  const jobIdPattern =
    "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";
  const directoryPattern = new RegExp(
    `^(\\d{8}T\\d{6}Z)(?:-\\d{2}|-${jobIdPattern})?$`,
  );
  for (const segment of segments) {
    const directoryMatch = directoryPattern.exec(segment);
    if (directoryMatch) {
      return parseUtcStamp(directoryMatch[1]);
    }
  }
  const filename = segments.at(-1) ?? path;
  const pgDumpPattern = new RegExp(
    `^pgdump-(\\d{8}T\\d{6}Z)(?:-${jobIdPattern})?\\.(?:sql\\.gz|pgdump)$`,
  );
  const pgDumpMatch = pgDumpPattern.exec(filename);
  if (pgDumpMatch) {
    return parseUtcStamp(pgDumpMatch[1]);
  }
  return null;
}

export function artifactLocalTimeLabel(
  path: string | null | undefined,
  studyTimeZone: string | null | undefined,
) {
  const timestamp = artifactTimestampFromPath(path);
  if (!timestamp || !studyTimeZone) {
    return null;
  }
  return formatDateTimeLabelWithOptions(timestamp, { timeZone: studyTimeZone });
}

export function humanizeOperationsJobTypeValue(value: string) {
    if (value === "exports") {
    return "Export Job";
  }
  if (value === "pg_dump_backup") {
    return "Postgres Backup Job";
  }
  if (value === "manual_pg_dump_backup") {
    return "Manual Postgres Backup Job";
  }
  if (value === "manual_exports") {
    return "Manual Export Job";
  }
  if (value === "nightly_exports") {
    return "Nightly Export Job";
  }
  return humanizeJobType(value);
}

export function humanizeOperationsJobType(row: Pick<OperationsFeedItem, "job_type">) {
  return humanizeOperationsJobTypeValue(row.job_type);
}

export function humanizeOperationsStatusValue(value: string) {
  return humanizeCaseStatus(value);
}

export function humanizeOperationsStatus(row: Pick<OperationsFeedItem | OperationsFeedOutput, "status">) {
  return humanizeOperationsStatusValue(row.status);
}

export function buildOperationsSummary(row: OperationsFeedItem) {
  if (row.output_summary) {
    return row.output_summary;
  }
  if (row.source) {
    return `Triggered by ${row.source}`;
  }
  return "—";
}

export function humanizeOperationsOutputType(output: OperationsFeedOutput) {
  return humanizeExportType(output.output_type);
}

export function describeOperationsOutput(output: OperationsFeedOutput) {
  return outputLabel(output);
}
