export type TaskTimingEvidence = {
  contract?: string | null;
  has_client_authored_task_started?: boolean | null;
  status?: string | null;
  [key: string]: unknown;
};

export function artifactTimingEvidence(artifact: unknown): TaskTimingEvidence | null {
  if (!artifact || typeof artifact !== "object" || !("timing_evidence" in artifact)) {
    return null;
  }
  const evidence = (artifact as { timing_evidence?: unknown }).timing_evidence;
  return evidence && typeof evidence === "object"
    ? (evidence as TaskTimingEvidence)
    : null;
}
