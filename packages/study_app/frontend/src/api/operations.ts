export type * from "./types";

import { apiFetch } from "./client";
import {
  JobSummary,
  OperationsFeedPageResponse,
  RaterStatusEmailQueueResponse,
} from "./types";

export async function queueOverdueScan() {
  return apiFetch<{ status: string }>("/api/jobs/overdue-scan", {
    method: "POST",
  });
}

export async function runPendingJobs() {
  return apiFetch<{ processed: number }>("/api/jobs/run-pending", {
    method: "POST",
  });
}

export async function runExports() {
  return apiFetch<JobSummary>("/api/exports", { method: "POST" });
}

export async function listOperationsFeed(params?: {
  job_type?: string;
  page?: number;
  page_size?: number;
  search?: string;
  source?: string;
  status?: string;
}) {
  const searchParams = new URLSearchParams();
  if (params?.job_type) {
    searchParams.set("job_type", params.job_type);
  }
  if (params?.status) {
    searchParams.set("status", params.status);
  }
  if (params?.source) {
    searchParams.set("source", params.source);
  }
  if (params?.search) {
    searchParams.set("search", params.search);
  }
  if (params?.page) {
    searchParams.set("page", String(params.page));
  }
  if (params?.page_size) {
    searchParams.set("page_size", String(params.page_size));
  }
  const query = searchParams.toString();
  return apiFetch<OperationsFeedPageResponse>(`/api/admin/operations/feed${query ? `?${query}` : ""}`);
}

export async function runPgDump() {
  return apiFetch<JobSummary>("/api/exports/pg-dump", { method: "POST" });
}

export async function sendRaterStatusEmails() {
  return apiFetch<RaterStatusEmailQueueResponse>(
    "/api/admin/operations/rater-status-emails/send",
    { method: "POST" },
  );
}
