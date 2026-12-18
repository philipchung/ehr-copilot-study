import { describe, expect, it } from "vitest";

import { artifactTimestampFromPath } from "./operationsDisplay";

const jobId = "123e4567-e89b-12d3-a456-426614174000";

describe("artifactTimestampFromPath", () => {
  it("parses legacy export directory stamps", () => {
    expect(
      artifactTimestampFromPath("/exports/20300501T090000Z/archive.json"),
    ).toBe("2030-05-01T09:00:00Z");
    expect(
      artifactTimestampFromPath("/exports/20300501T090000Z-02/archive.json"),
    ).toBe("2030-05-01T09:00:00Z");
  });

  it("parses scheduled_at-job_id export directory stamps", () => {
    expect(
      artifactTimestampFromPath(`/exports/20300501T090000Z-${jobId}/archive.json`),
    ).toBe("2030-05-01T09:00:00Z");
  });

  it("parses legacy and scheduled_at-job_id pg_dump filenames", () => {
    expect(
      artifactTimestampFromPath("/backups/pgdump-20300501T090000Z.sql.gz"),
    ).toBe("2030-05-01T09:00:00Z");
    expect(
      artifactTimestampFromPath(`/backups/pgdump-20300501T090000Z-${jobId}.sql.gz`),
    ).toBe("2030-05-01T09:00:00Z");
    expect(
      artifactTimestampFromPath(`/backups/pgdump-20300501T090000Z-${jobId}.pgdump`),
    ).toBe("2030-05-01T09:00:00Z");
  });

  it("returns null for nullish and malformed paths", () => {
    expect(artifactTimestampFromPath(null)).toBeNull();
    expect(artifactTimestampFromPath(undefined)).toBeNull();
    expect(artifactTimestampFromPath("/exports/not-a-stamp/archive.json")).toBeNull();
    expect(
      artifactTimestampFromPath("/exports/20300501T090000Z-not-a-job/archive.json"),
    ).toBeNull();
    expect(
      artifactTimestampFromPath("/backups/pgdump-20300501T090000Z-not-a-job.sql.gz"),
    ).toBeNull();
    expect(
      artifactTimestampFromPath("/backups/pgdump-20300501T090000Z-not-a-job.pgdump"),
    ).toBeNull();
  });

  it("returns null for invalid calendar values", () => {
    expect(
      artifactTimestampFromPath("/exports/20300230T090000Z/archive.json"),
    ).toBeNull();
    expect(
      artifactTimestampFromPath("/exports/20301301T090000Z/archive.json"),
    ).toBeNull();
    expect(
      artifactTimestampFromPath("/backups/pgdump-20300501T246000Z.sql.gz"),
    ).toBeNull();
  });
});
